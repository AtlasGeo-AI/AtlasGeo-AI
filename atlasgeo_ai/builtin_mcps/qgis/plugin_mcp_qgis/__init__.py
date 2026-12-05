def classFactory(iface):
    from .plugin import QgisMCPPlugin

    return QgisMCPPlugin(iface)
