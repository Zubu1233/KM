"""Separate worker entry point; SAP automation is not enabled."""
import sys


def main() -> int:
    print(
        "O worker SAP ainda nao esta implementado. As solicitacoes permanecem "
        "persistidas na fila e nenhuma automacao foi iniciada."
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
