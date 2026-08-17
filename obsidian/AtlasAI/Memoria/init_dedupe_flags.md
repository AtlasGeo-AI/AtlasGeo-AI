# init_dedupe_flags

> init, default, simplificacion, cli

atlas-ai init solo acepta --default (dest default_flag) para modo no interactivo. El posicional 'default' y -y/--yes se ELIMINARON por redundantes (todos hacían lo mismo). En _cmd_init: default = bool(getattr(args, 'default_flag', False)); yes = default. No usar 'atlas-ai init default' (sin --) ni 'init --yes'.
