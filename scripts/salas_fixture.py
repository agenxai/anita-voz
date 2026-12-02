"""Process-importable fixture injection, never part of product startup."""
from anita import assistant
from scripts.probar_historial_audio import SyntheticCRM


class FixtureAnita(assistant.Anita):
    def __init__(self):
        super().__init__(crm=SyntheticCRM(company='PRUEBA Finca Voz Historial',first='Ana',last='Prueba'))


async def fixture_entrypoint(ctx):
    assistant.Anita=FixtureAnita
    await assistant.entrypoint(ctx)
