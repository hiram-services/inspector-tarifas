from __future__ import annotations

from pathlib import Path
from typing import List

import pandas as pd
from openpyxl.utils import get_column_letter

from .modelos import CampoEsquemaUnificado, GrupoColumna, TablaNormalizada


class ExportadorExcel:
    """Genera el archivo Excel multi-hoja (3 hojas) en data/salida."""

    def exportar(
        self,
        ruta_salida: Path,
        inventario: List[TablaNormalizada],
        grupos: List[GrupoColumna],
        esquema: List[CampoEsquemaUnificado],
    ) -> Path:
        ruta_salida.parent.mkdir(parents=True, exist_ok=True)

        df_inv = pd.DataFrame(
            [
                {
                    "nombre_pdf": t.nombre_pdf,
                    "tipo_proveedor": t.tipo_proveedor,
                    "proveedor": t.proveedor,
                    "numero_tabla": t.numero_tabla,
                    "pagina_tabla": t.pagina_tabla,
                    "tipo_estructura": t.tipo_estructura,
                    "contexto_normas": t.contexto_normas,
                    "columnas_para_cotizar": t.columnas_para_cotizar,
                    "columnas_inferidas": t.columnas_inferidas,
                }
                for t in inventario
            ]
        )

        df_grupos = pd.DataFrame(
            [
                {
                    "columna_canonica": g.columna_canonica,
                    "frecuencia_total": g.frecuencia_total,
                    "variantes_detectadas": "; ".join(g.variantes),
                    "ejemplos_pdf": "; ".join(g.ejemplos_pdf),
                }
                for g in grupos
            ]
        )

        df_esquema = pd.DataFrame(
            [
                {
                    "tabla_destino": e.tabla_destino,
                    "campo": e.campo,
                    "tipo_dato": e.tipo_dato,
                    "obligatorio": e.obligatorio,
                    "origen_columnas": e.origen_columnas,
                    "descripcion": e.descripcion,
                }
                for e in esquema
            ]
        )

        with pd.ExcelWriter(ruta_salida, engine="openpyxl") as writer:
            df_inv.to_excel(writer, sheet_name="Inventario_Tablas", index=False)
            df_grupos.to_excel(writer, sheet_name="Grupos_Columnas_Parecidas", index=False)
            df_esquema.to_excel(writer, sheet_name="Propuesta_Esquema_Unificado", index=False)

            for sheet_name in writer.sheets:
                ws = writer.sheets[sheet_name]
                ws.freeze_panes = "A2"
                for col_idx, col_cells in enumerate(ws.columns, start=1):
                    max_len = max(len(str(c.value or "")) for c in col_cells)
                    ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 4, 65)

        return ruta_salida