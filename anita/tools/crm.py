"""Puente LiveKit → servicio CRM; no conoce HTTP ni credenciales."""

from collections.abc import Callable

from livekit.agents import RunContext, function_tool
from livekit.agents.llm import ToolError

from anita.services.crm import CRMError, CRMOperations, Stage


class CRMTools:
    def __init__(self, service_factory: Callable[[], CRMOperations]) -> None:
        self._service_factory = service_factory

    @property
    def tools(self):
        return [self.buscar_empresa, self.buscar_persona, self.crear_empresa,
                self.crear_oportunidad, self.crear_persona, self.actualizar_empresa,
                self.actualizar_persona, self.actualizar_oportunidad]

    async def _crm_call(self, method: str, *, _context=None, **arguments):
        from anita.observability.runtime import observe_tool
        import asyncio
        try:
            service = self._service_factory()
            result = await getattr(service, method)(**arguments)
            observe_tool(_context,method,arguments,result,'done','observed_result')
            return result
        except asyncio.CancelledError:
            observe_tool(_context,method,arguments,None,'cancelled','unknown')
            raise
        except CRMError as exc:
            observe_tool(_context,method,arguments,None,'error','unknown' if exc.outcome_unknown else 'rejected')
            message = str(exc)
            if exc.outcome_unknown:
                message += " Resultado incierto: la escritura puede haberse completado. Busque el registro en Twenty antes de reintentar."
            raise ToolError(message) from None
        except Exception:
            observe_tool(_context,method,arguments,None,'error','unknown')
            raise

    @function_tool()
    async def buscar_empresa(self, context: RunContext, nombre: str) -> dict:
        """Buscar empresas por nombre antes de relacionar registros. Devuelve hasta 10 IDs y nombres; ante varias coincidencias, aclarar con el usuario."""
        return await self._crm_call("search_companies", _context=context, name=nombre)

    @function_tool()
    async def buscar_persona(self, context: RunContext, correo: str) -> dict:
        """Buscar una persona por su correo exacto. Devuelve ID y empresa asociada; no permite listar todos los contactos."""
        return await self._crm_call("search_people", _context=context, email=correo)

    @function_tool()
    async def crear_empresa(self, context: RunContext, nombre: str, sitio_web: str = "") -> dict:
        """Crear o resolver la empresa/finca real al registrar una necesidad detectada en conversación, sin exigir que pidan usar CRM. Conservar el nombre completo dado, sin quitar palabras ni prefijos. Web opcional declarada. Si existe, no se modifica."""
        context.disallow_interruptions()
        return await self._crm_call("create_company", _context=context, name=nombre, website=sitio_web)

    @function_tool()
    async def crear_persona(self, context: RunContext, nombres: str, empresa_id: str, apellidos: str = "", correo: str = "", telefono: str = "") -> dict:
        """Crear una persona asociada a una empresa real cuyo ID devolvió el CRM. Correo y teléfono internacional opcionales. Reutiliza identidad existente sin editarla; rechaza conflictos de empresa."""
        context.disallow_interruptions()
        return await self._crm_call("create_person", _context=context, first_name=nombres, last_name=apellidos, company_id=empresa_id, email=correo, phone=telefono)

    @function_tool()
    async def crear_oportunidad(self, context: RunContext, nombre: str, empresa_id: str, persona_id: str = "", necesidad: str = "", monto: str = "", moneda: str = "", etapa: Stage = "NEW") -> dict:
        """Registrar proactivamente una necesidad concreta, con empresa y contacto real asociados. Redactar nombre/título y necesidad fielmente desde la conversación, sin pedir al productor esos campos internos. NEW por defecto. Omitir monto/moneda no declarados; si los dieron, monto decimal sin miles y moneda ISO."""
        context.disallow_interruptions()
        return await self._crm_call("create_opportunity", _context=context, name=nombre, company_id=empresa_id, person_id=persona_id, requirement=necesidad, amount=monto, currency=moneda, stage=etapa)

    @function_tool()
    async def actualizar_empresa(self, context: RunContext, empresa_id: str, nombre: str | None = None, sitio_web: str | None = None) -> dict:
        """Corregir nombre o web de la empresa/finca ya identificada por su ID real del CRM. Enviar solo datos corregidos por el interlocutor; omitir los demás. Mantiene el mismo registro y sus relaciones, sin borrar ni fusionar empresas."""
        context.disallow_interruptions()
        return await self._crm_call("update_company", _context=context, company_id=empresa_id, name=nombre, website=sitio_web)

    @function_tool()
    async def actualizar_persona(self, context: RunContext, persona_id: str, nombres: str | None = None, apellidos: str | None = None, correo: str | None = None, telefono: str | None = None) -> dict:
        """Completar o corregir el contacto existente, por ejemplo teléfono recibido después del alta. Usar el ID real ya obtenido y solo campos aportados o corregidos; teléfono internacional con indicativo. Omisiones conservan datos, no borra ni cambia empresa. Nunca crear otra persona para corregirla."""
        context.disallow_interruptions()
        return await self._crm_call("update_person", _context=context, person_id=persona_id, first_name=nombres, last_name=apellidos, email=correo, phone=telefono)

    @function_tool()
    async def actualizar_oportunidad(self, context: RunContext, oportunidad_id: str, nombre: str | None = None, necesidad: str | None = None, monto: str | None = None, moneda: str | None = None, etapa: Stage | None = None, persona_id: str | None = None) -> dict:
        """Corregir la solicitud ya registrada usando su ID real; no crear otra por una corrección. Omitir campos no cambiados, incluida etapa (no reiniciarla a NEW). Cambiar etapa solo por instrucción explícita; monto y moneda juntos y verificados. Contacto debe pertenecer a la misma empresa; no cambia empresa ni borra campos."""
        context.disallow_interruptions()
        return await self._crm_call("update_opportunity", _context=context, opportunity_id=oportunidad_id, name=nombre, requirement=necesidad, amount=monto, currency=moneda, stage=etapa, person_id=persona_id)
