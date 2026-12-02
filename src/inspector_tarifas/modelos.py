from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import pandas as pd


@dataclass
class MetadatosArchivo:
    nombre_pdf: str
    tipo_proveedor: str
    proveedor: str

    @classmethod
    def desde_nombre_archivo(cls, nombre_pdf: str) -> "MetadatosArchivo":
        stem = nombre_pdf.rsplit(".", 1)[0]
        partes = [p.strip() for p in stem.split("_") if p.strip()]
        if len(partes) >= 2:
            tipo = partes[0].upper()
            prov = partes[1].upper()
        elif len(partes) == 1:
            tipo = "DESCONOCIDO"
            prov = partes[0].upper()
        else:
            tipo = "DESCONOCIDO"
            prov = "DESCONOCIDO"
        return cls(nombre_pdf=nombre_pdf, tipo_proveedor=tipo, proveedor=prov)


@dataclass
class ContextoDocumento:
    """Memoria acumulada de normas vistas en un mismo PDF."""
    normas_acumuladas: List[str] = field(default_factory=list)

    def registrar_normas(self, normas: List[str]) -> None:
        for n in normas:
            if n not in self.normas_acumuladas:
                self.normas_acumuladas.append(n)


@dataclass
class TablaCruda:
    pagina: int
    df: pd.DataFrame
    metodo_extraccion: str  # "lattice" | "stream" | "texto_libre"
    bbox: Optional[Tuple[float, float, float, float]] = None
    texto_previo: str = ""
    tiene_precios: bool = True


@dataclass
class TablaNormalizada:
    nombre_pdf: str
    tipo_proveedor: str
    proveedor: str
    numero_tabla: int
    pagina_tabla: int
    tipo_estructura: str
    contexto_normas: str
    columnas: List[str]
    columnas_inferidas: bool

    @property
    def columnas_para_cotizar(self) -> str:
        return "; ".join(self.columnas)


@dataclass
class GrupoColumna:
    columna_canonica: str
    variantes: List[str]
    frecuencia_total: int
    ejemplos_pdf: List[str]


@dataclass
class CampoEsquemaUnificado:
    tabla_destino: str
    campo: str
    tipo_dato: str
    obligatorio: str
    origen_columnas: str
    descripcion: str