"""Cerebros: cómo se arman (prompt, plugins, claves, servidor local), cuáles funcionan ahora y cómo se
cambian o se reconstruyen. Un cerebro que falla se descarta y se vuelve a armar en el próximo pedido."""
import asyncio
import json
import os
import shutil
import threading
import time
from pathlib import Path

from axiom import config, gpu_comfy, vram

AVISO_LOCAL_CON_COMFY = ("ComfyUI está abierto: sigo con un cerebro online (el modelo local no cabe junto a ComfyUI en "
                         "la GPU). Vuelvo al local apenas se cierre.")


class CerebrosMixin:
    def _prompt(self, extra: str | None) -> str:
        texto = (self.raiz / "prompts" / "sistema.md").read_text(encoding="utf-8")
        # Sin esto el modelo local inventó C:/Users/michaelj (visto 2026-10-15).
        texto += f"\n\nCarpeta del usuario: {Path.home()} (Escritorio: {Path.home() / 'Desktop'})."
        if extra:
            texto += "\n\n" + (self.raiz / extra).read_text(encoding="utf-8")
        catalogo = self.habilidades.catalogo()
        return f"{texto}\n\n{catalogo}" if catalogo else texto

    def _mcp_externos(self) -> dict:
        ruta = self.raiz / "config" / "mcp.json"
        return json.loads(ruta.read_text(encoding="utf-8")).get("mcpServers", {}) if ruta.exists() else {}

    def _cerebro(self, nombre: str):
        if nombre in self._cerebros:
            return self._cerebros[nombre]
        c = self.cfg["cerebros"].get(nombre)
        if c is None:
            raise RuntimeError(f"cerebro '{nombre}' no está en config/axiom.yaml")
        prompt = self._prompt(c.get("prompt_extra"))
        plugins = c.get("plugins", "*")
        if c["tipo"] == "claude":
            from axiom.cerebros.claude_agent import CerebroClaude

            cerebro = CerebroClaude(prompt, self.registro, self.centinela, modelo=c.get("modelo", "sonnet"),
                                    directorio=c.get("directorio"), max_turnos=c.get("max_turnos", 30),
                                    mcp_externos=self._mcp_externos(), plugins=plugins, bus=self.bus)
        else:
            from axiom.cerebros.openai_compat import CerebroOpenAI

            clave = os.environ.get(c["clave_env"], "") if c.get("clave_env") else ""
            if c.get("clave_env") and not clave:
                raise RuntimeError(f"falta {c['clave_env']} en .env")
            arranque = [str(self.raiz / a) if (self.raiz / a).exists() else a for a in c["arranque"]] if c.get("arranque") else None
            cerebro = CerebroOpenAI(nombre, c["base_url"], c["modelo"], prompt, self.registro, api_key=clave,
                                    plugins=plugins, extra_body=c.get("extra_body"), arranque=arranque, bus=self.bus,
                                    max_tokens=c.get("max_tokens"), modelo_respaldo=c.get("modelo_respaldo"),
                                    # regla de la VRAM (axiom/vram.py): el llama-server propio se apaga tras el plazo
                                    antes_de_arrancar=self._soltar_gemma,
                                    apagar_tras_s=vram.plazo() if c.get("arranque") else None,
                                    primer_token_s=c.get("primer_token_s"),
                                    intentos_por_modelo=c.get("intentos_por_modelo", 1),
                                    mas_modelos=(lambda: self._modelos_gemini(clave)) if c.get("todos_los_modelos") else None)
        self._cerebros[nombre] = cerebro
        return cerebro

    def _modelos_gemini(self, clave: str) -> list[str]:
        """Los modelos de cerebro que tu clave ve en la API (la lista de Configuración > Cerebros, en
        data/modelos_gemini.json), del más rápido al más lento. Con más de un día se renueva en segundo plano."""
        from axiom import modelos

        ruta = self.raiz / "data" / "modelos_gemini.json"
        try:
            vieja = time.time() - ruta.stat().st_mtime > 86400
        except OSError:
            vieja = True
        if vieja and clave and not self.__dict__.get("_renovando_modelos"):
            self._renovando_modelos = True

            def renovar() -> None:
                try:
                    modelos.modelos_google(clave, ruta)
                except Exception:
                    pass  # sin red: queda la lista de antes
                finally:
                    self._renovando_modelos = False
            threading.Thread(target=renovar, daemon=True, name="modelos-gemini").start()
        return sorted((m["id"] for m in modelos.guardados(ruta) if modelos.sirve_de_cerebro(m)), key=modelos.orden)

    def _soltar_gemma(self) -> None:
        """El modelo local va a cargarse: si Gemma tiene la GPU, se suelta (16 GB no alcanzan para los dos)."""
        if self.stt is not None and self.stt.motor == "gemma-audio":
            self.stt.soltar_gemma()

    def _gpu_para_gemma(self) -> None:
        """Gemma va a escuchar: apaga el modelo local (llama-server) para liberar la VRAM. El chat no pierde nada:
        el historial vive en AXIOM y se reenvía completo en cada pedido."""
        cerebro = self._cerebros.get("local")
        if cerebro is not None and hasattr(cerebro, "detener_servidor"):
            cerebro.detener_servidor()

    def disponibles(self) -> dict[str, bool]:
        """Qué cerebros pueden funcionar ahora (para atenuar los que no en el HUD)."""
        estado = {}
        for nombre, c in self.cfg["cerebros"].items():
            if c["tipo"] == "claude":
                estado[nombre] = bool(shutil.which("claude")) or bool(os.environ.get("ANTHROPIC_API_KEY"))
            elif c.get("clave_env"):
                estado[nombre] = bool(os.environ.get(c["clave_env"]))
            else:
                estado[nombre] = not c.get("arranque") or Path(c["arranque"][0]).exists()
        return estado

    def activar(self, nombre: str) -> bool:
        if nombre not in self.cfg["cerebros"]:
            self.bus.emitir("error", texto=f"no conozco el cerebro '{nombre}'")
            return False
        if nombre == "local" and gpu_comfy.abierto():  # regla 2 de axiom/gpu_comfy.py
            self._antes_de_comfy["cerebro"] = "local"  # lo querías: vuelve solo cuando se cierre ComfyUI
            self._guardia_comfy()
            self.bus.emitir("cerebro", nombre=self.activo)  # la bandeja vuelve a marcar el que sigue activo
            self.bus.emitir("estado", valor=AVISO_LOCAL_CON_COMFY)
            return False
        self.activo = nombre
        self.bus.emitir("cerebro", nombre=nombre)
        self._precalentar(nombre)
        return True

    def _precalentar(self, nombre: str) -> None:
        """El modelo local se carga al elegirlo, no en tu primer pedido (35B: ~85 s la primera vez)."""
        if not (self.bucle and self.cfg["cerebros"][nombre].get("arranque")):
            return

        async def cargar():
            try:
                self.bus.emitir("estado", valor="cargando el modelo local…")
                await self._cerebro(nombre).precalentar()
                self.bus.emitir("estado", valor="modelo local listo")
            except Exception as e:
                self.bus.emitir("error", texto=f"no pude cargar el modelo local: {e}")

        self.bucle.create_task(cargar())

    # ---------- ComfyUI y la GPU (axiom/gpu_comfy.py) ----------

    def cerebro_online(self) -> str | None:
        """El primer cerebro con internet que puede andar: el de respaldo primero (Gemini), si no Claude."""
        disponibles = self.disponibles()
        for nombre in [*self.cfg.get("respaldo", []), "gemini", "claude"]:
            c = self.cfg["cerebros"].get(nombre) or {}
            if nombre != "local" and disponibles.get(nombre) and not c.get("arranque"):
                return nombre
        return None

    def _guardia_comfy(self) -> None:
        from axiom import vigia

        if not gpu_comfy.estado["guardia"]:
            vigia.seguir(vigia.GuardiaComfy(lambda: config.obtener(self.cfg, "comfyui.cerrar_tras_min", 5)))

    def soltar_para_comfy(self) -> list[str]:
        """Regla 1, desde el hilo del plugin: lo hace en el bucle de AXIOM y espera (la voz y los cerebros viven ahí)."""
        if not self.bucle:
            return []
        return asyncio.run_coroutine_threadsafe(self._soltar_para_comfy(), self.bucle).result(90)

    async def _soltar_para_comfy(self) -> list[str]:
        hechos = []
        if self.activo == "local":
            online = self.cerebro_online()
            if online:
                self._antes_de_comfy["cerebro"] = "local"
                self.activar(online)
                hechos.append(f"pasé a {online.capitalize()} mientras uses ComfyUI")
        local = self._cerebros.get("local")
        if local is not None and hasattr(local, "detener_servidor"):
            await asyncio.to_thread(local.detener_servidor)  # el chat no se pierde: vive en AXIOM
            hechos.append("apagué el modelo local")
        if self.stt is not None:
            if self.stt.motor == "gemma-audio":
                self._antes_de_comfy["stt"] = "gemma-audio"
                self.stt.soltar_gemma()
                self.stt.motor = "gemini" if os.environ.get("GEMINI_API_KEY") else "local"
                hechos.append("solté a Gemma de la voz (mientras tanto transcribe Gemini)")
            self.stt.soltar_whisper()  # vuelve a cargar sola al aplaudir (~5 s)
        if getattr(self, "voz", None) is not None and self.voz.soltar_gpu():
            hechos.append("la voz pasa a la CPU (vuelve a la GPU cuando cierres ComfyUI)")
        if getattr(self, "vision_local", None) is not None and self.vision_local.soltar():
            hechos.append("apagué MiniCPM (las cámaras las mira Gemini mientras tanto)")
        self._guardia_comfy()
        if hechos:
            self.bus.emitir("estado", valor="ComfyUI: " + "; ".join(hechos))
        return hechos

    def volver_de_comfy(self) -> None:
        """ComfyUI se cerró (desde el hilo del Vigia): vuelve el modelo local y Gemma, si eran los tuyos."""
        if self.bucle:
            asyncio.run_coroutine_threadsafe(self._volver_de_comfy(), self.bucle)

    async def _volver_de_comfy(self) -> None:
        hechos = []
        motor = self._antes_de_comfy.pop("stt", None)
        if motor and self.stt is not None and self.stt.motor != motor:
            self.stt.motor = motor  # Gemma se carga cuando vuelvas a hablar
            hechos.append("la voz vuelve a Gemma")
        if self._antes_de_comfy.pop("cerebro", None) == "local" and self.activo != "local" and self.activar("local"):
            hechos.append("vuelvo al modelo local")
        if hechos:
            self.bus.emitir("estado", valor="ComfyUI se cerró: " + "; ".join(hechos))

    async def _descartar(self, nombre: str) -> None:
        """Un cerebro que falló se reconstruye en el próximo pedido (cliente roto, servidor caído)."""
        cerebro = self._cerebros.pop(nombre, None)
        if cerebro:
            try:
                await cerebro.cerrar()
            except Exception:
                pass
