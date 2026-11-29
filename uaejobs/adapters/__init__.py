from .ats import discover as ats_discover
from .jsonld import discover as jsonld_discover

def discover(source,client):
    return jsonld_discover(source,client) if source['kind']=='jsonld' else ats_discover(source,client)
