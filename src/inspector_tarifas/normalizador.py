from __future__ import annotations

import re
from typing import List, Tuple

import pandas as pd

from .modelos import ContextoDocumento, MetadatosArchivo, TablaCruda, TablaNormalizada


# Exige separador y al menos un dígito para evitar falsos positivos (NOMINAL, NOMBRE, etc.)
REGEX_NOM = re.compile(
    r"\b(?:PROY-)?(?:NOM|NMX|IFT)[-\s][A-Z0-9/\-]*\d[A-Z0-9/\-]*\b", re.I
)
REGEX_PRECIO = re.compile(
    r"(?:\$\s*\d[\d\s,]*(?:\.\d{1,2})?|\b\d{1,3}(?:[,\s]\d{3})+(?:\.\d{2})?\b|por\s+cotizaci[oó]n)",
    re.I,
)
REGEX_HEREDA_NORMAS = re.compile(
    r"aplica\s+para\s+todas\s+las\s+normas|todas\s+las\s+normas", re.I
)
REGEX_MEMBRETE = re.compile(
    r"\b(c[oó]digo|revisi[oó]n|versi[oó]n|horario\s+de\s+atenci[oó]n|vigente\s+a\s+partir|lista\s+de\s+precios\s+general)\b",
    re.I,
)
PALABRAS_SERVICIO = {
    "certificado",
    "certificacion",
    "informe",
    "ampliacion",
    "renovacion",
    "correccion",
    "seguimiento",
    "visita",
    "dictamen",
    "titularidad",
    "solicitud",
}


class NormalizadorTabla:
    """Limpia, clasifica, fusiona tablas multipágina y unifica tablas auxiliares."""

    def procesar_documento(
        self,
        meta: MetadatosArchivo,
        tablas_crudas: List[TablaCruda],
        texto_pag1: str,
    ) -> List[TablaNormalizada]:
        ctx = ContextoDocumento()
        ctx.registrar_normas(self._extraer_normas(texto_pag1))

        por_pagina: dict[int, List[TablaCruda]] = {}
        for t in tablas_crudas:
            por_pagina.setdefault(t.pagina, []).append(t)

        intermedias: List[TablaNormalizada] = []
        for pag in sorted(por_pagina.keys()):
            lista_pag = por_pagina[pag]
            auxiliares = [
                t
                for t in lista_pag
                if not t.tiene_precios
                and t.metodo_extraccion != "texto_libre"
                and not self._es_tabla_membrete(t.df)
            ]
            con_precio = [
                t for t in lista_pag if t.tiene_precios or t.metodo_extraccion == "texto_libre"
            ]

            if auxiliares and con_precio:
                cols_aux: List[str] = []
                for aux in auxiliares:
                    c_aux, _, _ = self._extraer_columnas_y_tipo(aux, ctx)
                    cols_aux.extend(c_aux)

                principal = con_precio[0]
                cols_prin, _, inferida = self._extraer_columnas_y_tipo(principal, ctx)
                cols_combinadas = self._deduplicar_orden(cols_aux + cols_prin)
                normas_ctx = self._resolver_contexto_normas(principal, ctx)

                intermedias.append(
                    TablaNormalizada(
                        nombre_pdf=meta.nombre_pdf,
                        tipo_proveedor=meta.tipo_proveedor,
                        proveedor=meta.proveedor,
                        numero_tabla=0,
                        pagina_tabla=pag,
                        tipo_estructura="compuesta_con_auxiliar",
                        contexto_normas=normas_ctx,
                        columnas=cols_combinadas,
                        columnas_inferidas=inferida,
                    )
                )
                for extra in con_precio[1:]:
                    intermedias.append(self._normalizar_individual(meta, extra, ctx))
            else:
                for t in con_precio:
                    intermedias.append(self._normalizar_individual(meta, t, ctx))

        fusionadas = self._fusionar_multipagina(intermedias)
        for idx, tabla in enumerate(fusionadas, start=1):
            tabla.numero_tabla = idx
        return fusionadas

    def _normalizar_individual(
        self, meta: MetadatosArchivo, cruda: TablaCruda, ctx: ContextoDocumento
    ) -> TablaNormalizada:
        if cruda.metodo_extraccion == "texto_libre":
            normas_ctx = self._resolver_contexto_normas(cruda, ctx)
            return TablaNormalizada(
                nombre_pdf=meta.nombre_pdf,
                tipo_proveedor=meta.tipo_proveedor,
                proveedor=meta.proveedor,
                numero_tabla=0,
                pagina_tabla=cruda.pagina,
                tipo_estructura="texto_libre_con_precios",
                contexto_normas=normas_ctx,
                columnas=["CONCEPTO", "PRECIO_BASE", "PRECIO_ADICIONAL"],
                columnas_inferidas=True,
            )

        columnas, tipo, inferida = self._extraer_columnas_y_tipo(cruda, ctx)
        normas_ctx = self._resolver_contexto_normas(cruda, ctx)

        return TablaNormalizada(
            nombre_pdf=meta.nombre_pdf,
            tipo_proveedor=meta.tipo_proveedor,
            proveedor=meta.proveedor,
            numero_tabla=0,
            pagina_tabla=cruda.pagina,
            tipo_estructura=tipo,
            contexto_normas=normas_ctx,
            columnas=columnas,
            columnas_inferidas=inferida,
        )

    def _es_celda_membrete(self, texto: str) -> bool:
        t = self._limpiar_header(texto)
        if not t:
            return True
        return len(t) > 90 or bool(REGEX_MEMBRETE.search(t))

    def _extraer_columnas_y_tipo(
        self, cruda: TablaCruda, ctx: ContextoDocumento
    ) -> Tuple[List[str], str, bool]:
        df = cruda.df.fillna("").astype(str).apply(lambda c: c.str.strip())
        df = self._propagar_celdas_combinadas(df)

        normas_df = self._extraer_normas(" ".join(df.values.flatten()))
        ctx.registrar_normas(normas_df)

        # Saltar fila 0 si es un membrete largo repetido horizontalmente (ej. LAB_ISATEL)
        while len(df) > 2 and self._es_fila_membrete_largo(df.iloc[0].tolist()):
            df = df.iloc[1:].reset_index(drop=True)

        fila0 = [self._limpiar_header(x) for x in df.iloc[0].tolist()]
        fila1 = [self._limpiar_header(x) for x in df.iloc[1].tolist()] if len(df) > 1 else []

        # Caso 1: Banner superior de normas y datos directos sin encabezado (ej. ORG_A&E)
        if self._es_banner_normas(fila0) and fila1 and self._fila_tiene_precio(fila1):
            ctx.registrar_normas(self._extraer_normas(" ".join(fila0)))
            cols = self._inferir_columnas_por_contenido(df.iloc[1:])
            return cols, "banner_normas", True

        # Caso 2: Sin encabezados (la fila 0 ya contiene precios o empieza directo con un código NOM/NMX)
        empieza_con_norma = bool(fila0 and REGEX_NOM.search(fila0[0]))
        if self._fila_tiene_precio(fila0) or empieza_con_norma:
            cols = self._inferir_columnas_por_contenido(df)
            return cols, "tabular_plana", True

        # Caso 3: Encabezado multinivel
        if fila1 and not self._fila_tiene_precio(fila1) and self._es_encabezado_multinivel(fila0, fila1):
            cols = self._aplanar_encabezados(fila0, fila1)
            cols = [c for c in self._resolver_subcolumnas_costo(cols, df.iloc[2:]) if not self._es_celda_membrete(c)]
            return cols, "multinivel", False

        # Caso 4: Encabezado normal en fila 0
        cols = [c for c in self._resolver_subcolumnas_costo(fila0, df.iloc[1:]) if not self._es_celda_membrete(c)]
        tipo = self._clasificar_tipo_estructura(cols)
        return cols, tipo, False

    def _es_tabla_membrete(self, df: pd.DataFrame) -> bool:
        """Detecta cuadros de control documental (CÓDIGO, REVISIÓN, etc.) para no unirlos como auxiliares."""
        if df.shape[0] > 3:
            return False
        texto = " ".join(df.astype(str).values.flatten())
        return bool(REGEX_MEMBRETE.search(texto))

    def _es_fila_membrete_largo(self, fila: List[str]) -> bool:
        texto = " ".join(self._limpiar_header(x) for x in fila if x.strip())
        if not texto:
            return True
        if REGEX_MEMBRETE.search(texto) and not re.search(
            r"\b(norma|precio|costo|tarifa|producto)\b", texto, re.I
        ):
            return True
        unicos = {self._limpiar_header(x) for x in fila if x.strip()}
        return len(unicos) == 1 and len(next(iter(unicos))) > 100

    def _propagar_celdas_combinadas(self, df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        for col in out.columns:
            serie = out[col].replace("", pd.NA)
            if not serie.isna().all():
                out[col] = serie.ffill().fillna("")
        return out

    def _es_banner_normas(self, fila: List[str]) -> bool:
        unicos = {x for x in fila if x}
        if len(unicos) == 1:
            texto = next(iter(unicos))
            return bool(REGEX_NOM.search(texto))
        return False

    def _fila_tiene_precio(self, fila: List[str]) -> bool:
        return any(REGEX_PRECIO.search(c) for c in fila)

    def _es_encabezado_multinivel(self, fila0: List[str], fila1: List[str]) -> bool:
        hay_repetidos = len(set(fila0)) < len(fila0)
        hay_texto_en_f1 = any(bool(x) for x in fila1)
        return hay_repetidos and hay_texto_en_f1

    def _aplanar_encabezados(self, fila0: List[str], fila1: List[str]) -> List[str]:
        cols: List[str] = []
        for h0, h1 in zip(fila0, fila1):
            if not h0 and not h1:
                continue
            if h0 and h1 and h0.lower() != h1.lower():
                cols.append(f"{h0} - {h1}")
            else:
                cols.append(h0 or h1)
        return cols

    def _resolver_subcolumnas_costo(self, cols: List[str], cuerpo: pd.DataFrame) -> List[str]:
        res = list(cols)
        for i in range(len(res) - 1):
            if res[i].lower() == res[i + 1].lower() and res[i] != "":
                col_izq = " ".join(cuerpo.iloc[:, i].tolist()) if not cuerpo.empty else ""
                col_der = " ".join(cuerpo.iloc[:, i + 1].tolist()) if not cuerpo.empty else ""
                if not REGEX_PRECIO.search(col_izq) and REGEX_PRECIO.search(col_der):
                    res[i] = f"{res[i]} - Especificación"
        return res

    def _inferir_columnas_por_contenido(self, df: pd.DataFrame) -> List[str]:
        cols: List[str] = []
        for idx in range(df.shape[1]):
            celdas = [str(v).strip() for v in df.iloc[:, idx].tolist() if str(v).strip()]
            if not celdas:
                cols.append("COLUMNA")
                continue
            con_precio = sum(1 for c in celdas if REGEX_PRECIO.search(c))
            con_nom = sum(1 for c in celdas if REGEX_NOM.search(c))
            if con_nom / len(celdas) >= 0.4:
                cols.append("NORMA")
            elif con_precio / len(celdas) >= 0.5:
                cols.append("PRECIO")
            else:
                cols.append("SERVICIO")
        return cols

    def _clasificar_tipo_estructura(self, cols: List[str]) -> str:
        lower_cols = [c.lower() for c in cols]
        texto = " ".join(lower_cols)
        if ("zona" in texto or "estado" in texto) and ("día" in texto or "dia" in texto):
            return "tabla_viaticos_visita"
        coincidencias_serv = sum(
            1 for c in lower_cols if any(p in c for p in PALABRAS_SERVICIO)
        )
        if coincidencias_serv >= 2:
            return "matriz_servicios"
        return "tabular_plana"

    def _resolver_contexto_normas(self, cruda: TablaCruda, ctx: ContextoDocumento) -> str:
        normas_previas = self._extraer_normas(cruda.texto_previo)
        if normas_previas:
            ctx.registrar_normas(normas_previas)
            return "; ".join(normas_previas)
        if REGEX_HEREDA_NORMAS.search(cruda.texto_previo) and ctx.normas_acumuladas:
            return "; ".join(ctx.normas_acumuladas)
        if ctx.normas_acumuladas:
            return "; ".join(ctx.normas_acumuladas[:10])
        return ""

    def _fusionar_multipagina(
        self, tablas: List[TablaNormalizada]
    ) -> List[TablaNormalizada]:
        if not tablas:
            return []
        fusionadas: List[TablaNormalizada] = [tablas[0]]
        ultima_pagina = tablas[0].pagina_tabla

        for actual in tablas[1:]:
            previa = fusionadas[-1]
            es_consecutiva = actual.pagina_tabla in (ultima_pagina, ultima_pagina + 1)
            mismas_cols = [c.lower() for c in actual.columnas] == [
                c.lower() for c in previa.columnas
            ]
            es_continuacion_sin_header = (
                actual.pagina_tabla == ultima_pagina + 1
                and actual.columnas_inferidas
                and len(actual.columnas) == len(previa.columnas)
                and previa.tipo_estructura != "texto_libre_con_precios"
            )
            if (es_consecutiva and mismas_cols) or es_continuacion_sin_header:
                ultima_pagina = max(ultima_pagina, actual.pagina_tabla)
                if actual.contexto_normas and actual.contexto_normas not in previa.contexto_normas:
                    previa.contexto_normas = "; ".join(
                        self._deduplicar_orden(
                            [
                                x.strip()
                                for x in (previa.contexto_normas + ";" + actual.contexto_normas).split(";")
                                if x.strip()
                            ]
                        )
                    )
            else:
                fusionadas.append(actual)
                ultima_pagina = actual.pagina_tabla
        return fusionadas

    @staticmethod
    def _extraer_normas(texto: str) -> List[str]:
        encontradas = [m.group(0).upper().strip("*") for m in REGEX_NOM.finditer(texto or "")]
        return list(dict.fromkeys(encontradas))

    @staticmethod
    def _limpiar_header(texto: str) -> str:
        return re.sub(r"\s+", " ", (texto or "").replace("\n", " ")).strip()

    @staticmethod
    def _deduplicar_orden(items: List[str]) -> List[str]:
        vistos = set()
        salida = []
        for x in items:
            k = x.lower()
            if k not in vistos:
                vistos.add(k)
                salida.append(x)
        return salida