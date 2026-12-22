"""mytube: get media files into Jellyfin libraries."""


def main() -> None:
    from .cli import main as cli_main

    cli_main()
