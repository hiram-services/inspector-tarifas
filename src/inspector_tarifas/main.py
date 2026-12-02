from __future__ import annotations

import argparse
from pathlib import Path
from typing import List

from .analizador import AnalizadorEsquema
from .exportador import ExportadorExcel
from .extractor import ExtractorPDF
from .modelos import MetadatosArchivo, TablaNormalizada
from .normalizador import NormalizadorTabla
import faulthandler
faulthandler.enable()

def ejecutar_pipeline(carpeta_entrada: Path, archivo_salida: Path, modo: str) -> None:
    pdfs = sorted(carpeta_entrada.glob("*.pdf"))
    if not pdfs:
        print(f"No se encontraron PDFs en {carpeta_entrada}")
        return

    extractor = ExtractorPDF(modo=modo)
    normalizador = NormalizadorTabla()
    analizador = AnalizadorEsquema()
    exportador = ExportadorExcel()

    inventario_total: List[TablaNormalizada] = []
    for pdf in pdfs:
        print(f"Procesando: {pdf.name} ...")
        meta = MetadatosArchivo.desde_nombre_archivo(pdf.name)
        crudas, texto_pag1 = extractor.extraer_pdf(pdf)
        normalizadas = normalizador.procesar_documento(meta, crudas, texto_pag1)
        inventario_total.extend(normalizadas)
        print(f"  -> {len(normalizadas)} tabla(s) registrada(s)")

    grupos = analizador.agrupar_columnas(inventario_total)
    esquema = analizador.generar_propuesta_esquema(grupos)
    ruta_final = exportador.exportar(archivo_salida, inventario_total, grupos, esquema)
    print(f"\nReporte generado exitosamente en: {ruta_final}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspector estructural de tarifas PDF.")
    parser.add_argument("--entrada", type=Path, default=Path("data/entrada"))
    parser.add_argument("--salida", type=Path, default=Path("data/salida/inventario_tarifas.xlsx"))
    parser.add_argument(
        "--modo",
        choices=["hibrido", "lattice", "stream"],
        default="hibrido",
        help="Modo de extracción Camelot (por defecto: hibrido).",
    )
    args = parser.parse_args()
    ejecutar_pipeline(args.entrada, args.salida, args.modo)


if __name__ == "__main__":
    main()