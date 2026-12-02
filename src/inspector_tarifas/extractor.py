from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

import camelot
import pandas as pd
import pdfplumber
import pymupdf

from .modelos import TablaCruda


REGEX_PRECIO = re.compile(
    r"(?:\$\s*\d[\d\s,]*(?:\.\d{1,2})?|\b\d{1,3}(?:[,\s]\d{3})+(?:\.\d{2})?\b|por\s+cotizaci[oó]n)",
    re.I,
)
REGEX_PALABRA_MONEDA = re.compile(r"\b(pesos|mxn|usd|iva|costo|precio|tarifa)\b", re.I)


class ExtractorPDF:
    """Extrae tablas usando Camelot (híbrido lattice->stream), pdfplumber y texto libre."""

    def __init__(self, modo: str = "hibrido") -> None:
        if modo not in {"hibrido", "lattice", "stream"}:
            raise ValueError("El modo debe ser 'hibrido', 'lattice' o 'stream'.")
        self.modo = modo

    def extraer_pdf(self, ruta_pdf: Path) -> Tuple[List[TablaCruda], str]:
        with pymupdf.open(str(ruta_pdf)) as doc:
            num_paginas = len(doc)
            texto_pag1 = doc[0].get_text("text") if num_paginas > 0 else ""
            textos_paginas = [doc[i].get_text("text") for i in range(num_paginas)]
            altos_paginas = [doc[i].rect.height for i in range(num_paginas)]

        resultados: List[TablaCruda] = []
        for num_pag in range(1, num_paginas + 1):
            tablas_pagina = self._extraer_pagina_segura(
                ruta_pdf,
                num_pag,
                textos_paginas[num_pag - 1],
                altos_paginas[num_pag - 1],
            )
            resultados.extend(tablas_pagina)

        return resultados, texto_pag1

    def _extraer_pagina_segura(
        self, ruta_pdf: Path, num_pag: int, texto_pag: str, alto_pag: float
    ) -> List[TablaCruda]:
        tablas: List[TablaCruda] = []

        if self.modo in {"hibrido", "lattice"}:
            cruda_lat = self._correr_camelot_sin_doc(ruta_pdf, num_pag, "lattice")
            tablas = (
                cruda_lat
                if self.modo == "lattice"
                else [t for t in cruda_lat if self._es_tabla_lattice_valida(t)]
            )

        # 1er fallback: Camelot stream
        hay_precios = any(t.tiene_precios for t in tablas)
        if (not tablas or not hay_precios) and self.modo in {"hibrido", "stream"}:
            cruda_str = self._correr_camelot_sin_doc(ruta_pdf, num_pag, "stream")
            validas_str = [t for t in cruda_str if self._es_tabla_stream_valida(t.df)]
            if validas_str:
                tablas = validas_str

        # 2do fallback: pdfplumber (sin onnxruntime)
        hay_precios = any(t.tiene_precios for t in tablas)
        if (not tablas or not hay_precios) and self.modo == "hibrido":
            tablas_plumber = self._correr_pdfplumber(ruta_pdf, num_pag)
            if tablas_plumber:
                tablas = tablas_plumber

        # Recuperar texto_previo con PyMuPDF para las tablas que encontró Camelot
        if tablas and any(t.metodo_extraccion in {"lattice", "stream"} for t in tablas):
            with pymupdf.open(str(ruta_pdf)) as doc:
                page = doc[num_pag - 1]
                for t in tablas:
                    if t.metodo_extraccion in {"lattice", "stream"} and t.bbox:
                        t.texto_previo = self._leer_texto_previo(page, t.bbox)

        # Último recurso: texto libre con precios
        if not tablas and self._tiene_texto_libre_con_precios(texto_pag):
            tablas.append(
                TablaCruda(
                    pagina=num_pag,
                    df=pd.DataFrame([["TEXTO_LIBRE", texto_pag.strip()]]),
                    metodo_extraccion="texto_libre",
                    bbox=None,
                    texto_previo=texto_pag[:500],
                    tiene_precios=True,
                )
            )

        return tablas

    def _correr_camelot_sin_doc(
        self, ruta_pdf: Path, num_pag: int, flavor: str
    ) -> List[TablaCruda]:
        try:
            kwargs = {"pages": str(num_pag), "flavor": flavor}
            if flavor == "lattice":
                kwargs["copy_text"] = ["v", "h"]
            tables = camelot.read_pdf(str(ruta_pdf), **kwargs)
        except Exception:
            return []

        salida: List[TablaCruda] = []
        for t in tables:
            df = self._limpiar_columnas_vacias(t.df.copy())
            if df.empty or df.shape[0] < 2:
                continue
            salida.append(
                TablaCruda(
                    pagina=num_pag,
                    df=df,
                    metodo_extraccion=flavor,
                    bbox=getattr(t, "_bbox", None),
                    texto_previo="",
                    tiene_precios=self._df_tiene_precios(df),
                )
            )
        return salida

    def _correr_pdfplumber(
        self, ruta_pdf: Path, num_pag: int
    ) -> List[TablaCruda]:
        salida: List[TablaCruda] = []
        try:
            with pdfplumber.open(str(ruta_pdf)) as pdf:
                page = pdf.pages[num_pag - 1]
                tablas = page.extract_tables() or page.extract_tables(
                    table_settings={
                        "vertical_strategy": "text",
                        "horizontal_strategy": "text",
                    }
                )
                texto_pag = page.extract_text() or ""
        except Exception:
            return []

        for datos in tablas:
            if not datos or len(datos) < 2:
                continue
            df = self._limpiar_columnas_vacias(pd.DataFrame(datos).fillna(""))
            if df.shape[1] < 2 or not self._df_tiene_precios(df):
                continue
            salida.append(
                TablaCruda(
                    pagina=num_pag,
                    df=df,
                    metodo_extraccion="pdfplumber",
                    bbox=None,
                    texto_previo=texto_pag[:500],
                    tiene_precios=True,
                )
            )
        return salida

    def _limpiar_columnas_vacias(self, df: pd.DataFrame) -> pd.DataFrame:
        mascara = df.astype(str).apply(lambda col: col.str.strip().ne("").any())
        return df.loc[:, mascara].reset_index(drop=True)

    def _es_tabla_lattice_valida(self, tabla: TablaCruda) -> bool:
        if tabla.df.shape[1] <= 1:
            return False
        total_celdas = tabla.df.size
        vacias = (tabla.df.astype(str).apply(lambda col: col.str.strip() == "")).sum().sum()
        if total_celdas > 0 and (vacias / total_celdas) > 0.75:
            return False
        return True

    def _es_tabla_stream_valida(self, df: pd.DataFrame) -> bool:
        if df.shape[1] < 2 or df.shape[0] < 2:
            return False
        filas_con_precio = sum(
            1 for _, row in df.iterrows() if REGEX_PRECIO.search(" ".join(str(v) for v in row.values))
        )
        return filas_con_precio >= 1

    def _df_tiene_precios(self, df: pd.DataFrame) -> bool:
        texto = " ".join(df.astype(str).values.flatten())
        return bool(REGEX_PRECIO.search(texto))

    def _tiene_texto_libre_con_precios(self, texto: str) -> bool:
        return bool(REGEX_PRECIO.search(texto) and REGEX_PALABRA_MONEDA.search(texto))

    def _leer_texto_previo(
        self, page: pymupdf.Page, bbox: Optional[Tuple[float, float, float, float]]
    ) -> str:
        if not bbox:
            return ""
        alto_pag = page.rect.height
        x1, y1, x2, y2 = bbox
        y_top_mupdf = max(0.0, alto_pag - y2)
        rect_superior = pymupdf.Rect(0, max(0.0, y_top_mupdf - 110), page.rect.width, y_top_mupdf)
        return page.get_text("text", clip=rect_superior).strip()