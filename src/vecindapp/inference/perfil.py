"""
Perfilador por componente y por ESTADO.

Responde a la pregunta que decide la viabilidad en vivo. Y la respuesta no es el
promedio: un flujo en directo no se puede "recuperar luego". Lo que importa es
el coste en el PEOR estado, porque es justo el que ocurre durante un incidente,
que es cuando el sistema no se puede permitir ir por detras.

    s/s <= 1.00  en S2  ->  apto para vivo
    s/s >  1.00  en S2  ->  acumula retraso justo durante el atraco
"""

from __future__ import annotations

import time
from collections import defaultdict
from contextlib import contextmanager


class Perfil:
    def __init__(self, activo: bool = True):
        self.activo = activo
        self.estado = "S0"                       # lo actualiza el bucle principal
        self.total: dict[tuple[str, str], float] = defaultdict(float)
        self.llamadas: dict[tuple[str, str], int] = defaultdict(int)
        self.reloj_estado: dict[str, float] = defaultdict(float)

    @contextmanager
    def medir(self, etiqueta: str):
        if not self.activo:
            yield
            return
        clave = (etiqueta, self.estado)
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.total[clave] += time.perf_counter() - t0
            self.llamadas[clave] += 1

    def sumar(self, etiqueta: str, segundos: float) -> None:
        if not self.activo:
            return
        clave = (etiqueta, self.estado)
        self.total[clave] += segundos
        self.llamadas[clave] += 1

    # ------------------------------------------------------------- informe --
    def resumen(self, ocupacion: dict[str, float], reloj_total: float,
                duracion: float) -> None:
        if not self.activo or duracion <= 0:
            return

        etiquetas = sorted({e for e, _ in self.total}, key=lambda e: -sum(
            v for (et, _), v in self.total.items() if et == e))
        estados = ["S0", "S1", "S2"]

        # tiempo no instrumentado (decodificacion + bucle), repartido por estado
        medido = sum(self.total.values())
        resto = max(0.0, reloj_total - medido)

        print()
        print("   PERFIL POR COMPONENTE Y ESTADO   (s de CPU por segundo de video EN ESE ESTADO)")
        print("   " + "-" * 76)
        print(f"   {'componente':<26}{'S0':>11}{'S1':>11}{'S2':>11}{'ms/llam':>11}")
        print("   " + "-" * 76)

        suma = {e: 0.0 for e in estados}
        for etq in etiquetas:
            fila, ms_total, n_total = [], 0.0, 0
            for est in estados:
                seg = self.total.get((etq, est), 0.0)
                n = self.llamadas.get((etq, est), 0)
                ms_total += seg
                n_total += n
                t_est = ocupacion.get(est, 0.0)
                ss = seg / t_est if t_est >= 2.0 else 0.0
                suma[est] += ss
                fila.append("-" if n == 0 else f"{ss:.3f}")
            ms = ms_total / n_total * 1000 if n_total else 0.0
            print(f"   {etq:<26}{fila[0]:>11}{fila[1]:>11}{fila[2]:>11}{ms:>11.1f}")

        # decodificacion: proporcional al tiempo de video, igual en los 3 estados
        dec = resto / duracion
        for e in estados:
            suma[e] += dec
        print(f"   {'(decodificacion y bucle)':<26}{dec:>11.3f}{dec:>11.3f}{dec:>11.3f}{'-':>11}")

        print("   " + "-" * 76)
        print(f"   {'TOTAL por estado':<26}"
              f"{suma['S0']:>11.3f}{suma['S1']:>11.3f}{suma['S2']:>11.3f}{'':>11}")
        pcts = [f"{ocupacion.get(e, 0) / duracion * 100:.0f}%" for e in estados]
        print(f"   {'ocupacion del video':<26}{pcts[0]:>11}{pcts[1]:>11}{pcts[2]:>11}")
        print("   " + "-" * 76)

        print()
        print("   VEREDICTO PARA OPERACION EN VIVO")
        for e in estados:
            if ocupacion.get(e, 0.0) < 2.0:
                continue
            v = suma[e]
            if v <= 1.0:
                print(f"      {e}: {v:.2f} s/s  OK, {(1 - v) * 100:.0f}% de margen")
            else:
                print(f"      {e}: {v:.2f} s/s  EXCEDE en {(v - 1) * 100:.0f}% "
                      f"-> acumula {(v - 1):.2f} s de retraso por segundo")
        peor = max((suma[e] for e in estados if ocupacion.get(e, 0) >= 2.0), default=0.0)
        print()
        if peor <= 1.0:
            print(f"   Apto para vivo: el peor estado observado cuesta {peor:.2f} s/s.")
        else:
            print(f"   NO apto para vivo todavia: el peor estado cuesta {peor:.2f} s/s.")
            print(f"   Hay que recortar un {(1 - 1 / peor) * 100:.0f}% del computo de ese estado.")
