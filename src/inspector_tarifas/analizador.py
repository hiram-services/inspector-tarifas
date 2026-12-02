from __future__ import annotations

import difflib
import re
import unicodedata
from collections import defaultdict
from typing import Dict, List

from .modelos import CampoEsquemaUnificado, GrupoColumna, TablaNormalizada


class AnalizadorEsquema:
    """Agrupa columnas parecidas y genera la propuesta de esquema unificado relacional."""

    REGLAS_CANONICAS: Dict[str, List[str]] = {
        "NORMA": ["norma", "nom", "nmx", "sector"],
        "SERVICIO_CONCEPTO": ["servicio", "concepto", "tramite", "solicitud", "ampliacion", "certificacion", "articulo"],
        "PRODUCTO_EQUIPO": ["producto", "tipo de producto", "equipo"],
        "ESPECIFICACION_TECNICA": ["tension", "especificacion", "tecnologia", "banda", "escenario", "metodo", "numeral"],
        "PRECIO_TARIFA": ["precio", "costo", "tarifa"],
        "TIEMPO_ENTREGA": ["tiempo", "entrega", "dias habiles", "dias naturales"],
        "MUESTRAS_PIEZAS": ["piezas", "muestras", "minimo"],
        "ZONA_VIATICOS": ["zona", "estados", "primer dia", "dia extra"],
        "REFERENCIA_LEGAL": ["referencia", "articulo"],
    }

    def agrupar_columnas(self, inventario: List[TablaNormalizada]) -> List[GrupoColumna]:
        conteo: Dict[str, int] = defaultdict(int)
        origenes: Dict[str, set] = defaultdict(set)

        for tabla in inventario:
            for col in tabla.columnas:
                col_limpia = col.strip()
                if not col_limpia:
                    continue
                conteo[col_limpia] += 1
                origenes[col_limpia].add(tabla.nombre_pdf)

        grupos: Dict[str, List[str]] = defaultdict(list)
        for col in conteo:
            canonica = self._asignar_canonica(col, list(grupos.keys()))
            grupos[canonica].append(col)

        resultado: List[GrupoColumna] = []
        for canonica, variantes in grupos.items():
            freq = sum(conteo[v] for v in variantes)
            pdfs = sorted({p for v in variantes for p in origenes[v]})
            resultado.append(
                GrupoColumna(
                    columna_canonica=canonica,
                    variantes=sorted(variantes),
                    frecuencia_total=freq,
                    ejemplos_pdf=pdfs[:5],
                )
            )
        resultado.sort(key=lambda g: g.frecuencia_total, reverse=True)
        return resultado

    def generar_propuesta_esquema(
        self, grupos: List[GrupoColumna]
    ) -> List[CampoEsquemaUnificado]:
        mapa_variantes = {g.columna_canonica: "; ".join(g.variantes[:6]) for g in grupos}
        return [
            CampoEsquemaUnificado(
                "tarifa_organismo / tarifa_laboratorio",
                "id_tarifa",
                "TEXT (PK)",
                "SI",
                "Generado",
                "Identificador único de la tarifa extraída.",
            ),
            CampoEsquemaUnificado(
                "tarifa_organismo / tarifa_laboratorio",
                "id_proveedor",
                "TEXT (FK -> organismo/laboratorio)",
                "SI",
                "Nombre del PDF (ORG_/LAB_)",
                "Referencia al organismo o laboratorio.",
            ),
            CampoEsquemaUnificado(
                "tarifa_organismo / tarifa_laboratorio",
                "id_norma",
                "TEXT (FK -> norma)",
                "SI",
                mapa_variantes.get("NORMA", "NORMA / contexto_normas"),
                "Norma NOM/NMX o trámite aplicable.",
            ),
            CampoEsquemaUnificado(
                "tarifa_organismo / tarifa_laboratorio",
                "id_servicio",
                "TEXT (FK -> servicio)",
                "SI",
                mapa_variantes.get("SERVICIO_CONCEPTO", "SERVICIO / CONCEPTO"),
                "Código de servicio estandarizado (24 códigos fijos).",
            ),
            CampoEsquemaUnificado(
                "tarifa_laboratorio / tarifa_organismo",
                "producto_o_especificacion",
                "TEXT",
                "NO",
                mapa_variantes.get("PRODUCTO_EQUIPO", "") + " | " + mapa_variantes.get("ESPECIFICACION_TECNICA", ""),
                "Producto, tensión, tecnología, banda o numeral de prueba.",
            ),
            CampoEsquemaUnificado(
                "tarifa_organismo / tarifa_laboratorio",
                "precio_base",
                "NUMERIC",
                "SI",
                mapa_variantes.get("PRECIO_TARIFA", "PRECIO / COSTO"),
                "Monto base sin IVA (o tarifa con/sin ajuste).",
            ),
            CampoEsquemaUnificado(
                "tarifa_organismo / tarifa_laboratorio",
                "precio_unidad_extra",
                "NUMERIC",
                "NO",
                mapa_variantes.get("ZONA_VIATICOS", "DIA EXTRA / MODELO ADICIONAL"),
                "Recargo por día extra, modelo adicional o escenario extra.",
            ),
            CampoEsquemaUnificado(
                "tarifa_organismo / tarifa_laboratorio",
                "unidad_cobro",
                "TEXT",
                "NO",
                "ZONA / ESCENARIO / MODELO / DIA",
                "Define sobre qué aplica la tarifa (fijo, por modelo, por día, por escenario).",
            ),
            CampoEsquemaUnificado(
                "tarifa_laboratorio",
                "piezas_minimas_y_tiempo",
                "TEXT",
                "NO",
                mapa_variantes.get("MUESTRAS_PIEZAS", "") + " | " + mapa_variantes.get("TIEMPO_ENTREGA", ""),
                "Muestras requeridas y días hábiles/naturales de entrega.",
            ),
            CampoEsquemaUnificado(
                "tarifa_organismo / tarifa_laboratorio",
                "fuente_pdf_y_pagina",
                "TEXT",
                "SI",
                "nombre_pdf + pagina_tabla",
                "Trazabilidad al documento origen para auditoría y manifiesto CSV.",
            ),
        ]

    def _asignar_canonica(self, col: str, existentes: List[str]) -> str:
        norm = self._normalizar(col)
        for canonica, keywords in self.REGLAS_CANONICAS.items():
            if any(k in norm for k in keywords):
                return canonica
        for ex in existentes:
            if difflib.SequenceMatcher(None, norm, self._normalizar(ex)).ratio() >= 0.80:
                return ex
        return norm.upper().replace(" ", "_")

    @staticmethod
    def _normalizar(texto: str) -> str:
        s = unicodedata.normalize("NFKD", texto.lower())
        s = "".join(ch for ch in s if not unicodedata.combining(ch))
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", s)).strip()