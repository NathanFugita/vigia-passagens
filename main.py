#!/usr/bin/env python3
"""Vigia de passagens: ponto de entrada.

  python main.py                     rodada normal (radar + Google Flights quando for a hora)
  python main.py --modo teste        só manda um aviso de teste no celular
  python main.py --modo diagnostico  testa cada fonte e manda o relatório no celular
  python main.py --simular           roda sem enviar avisos nem salvar memória
"""

import argparse
import sys
import traceback

import comum
import google_flights
import radar


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modo", default="normal", choices=["normal", "teste", "diagnostico"])
    ap.add_argument("--simular", action="store_true")
    args = ap.parse_args()
    comum.SIMULAR = args.simular
    cfg = comum.carregar_config()

    if args.modo == "teste":
        ok = comum.notificar("Vigia de passagens ligado",
                             "Se este aviso chegou, as notificações estão funcionando.",
                             prioridade=4, tags=["white_check_mark"])
        print("Teste enviado." if ok else "Teste falhou: confira o NTFY_TOPIC.")
        return 0

    if args.modo == "diagnostico":
        linhas = []
        for parte in (radar.diagnostico, google_flights.diagnostico):
            try:
                linhas += parte(cfg)
            except Exception as e:
                traceback.print_exc()
                linhas.append(f"✗ erro inesperado em {parte.__module__}: {e}")
        relatorio = "\n".join(linhas)
        print(relatorio)
        comum.notificar("Diagnóstico do vigia", relatorio, prioridade=3, tags=["mag"])
        return 0

    salvar = not args.simular
    precos = google_flights.precos_dinheiro()
    try:
        precos = google_flights.rodar(cfg, simular=args.simular, salvar=salvar) or precos
    except Exception:
        print("! erro no Google Flights:")
        traceback.print_exc()
    try:
        radar.rodar(cfg, precos, salvar=salvar)
    except Exception:
        print("! erro no radar:")
        traceback.print_exc()
    return 0


if __name__ == "__main__":
    sys.exit(main())
