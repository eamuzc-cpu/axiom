"""Laboratorio de código (propuesta 7 del informe de mejoras): Claude Code trabaja en una COPIA AISLADA (un git worktree
con su propia rama), AXIOM corre las pruebas con tiempo límite y te muestra el diff. La versión estable no se toca
hasta que apruebes «Integrar».

  1. «Axi, en el laboratorio: arregla X» (o /lab arregla X) -> worktree <repo>-lab/<id> en la rama lab/<id>
  2. Claude Code se abre ahí con tu pedido y las reglas del laboratorio (no tocar claves, permisos ni data/); puede
     editar sin pedir permiso archivo por archivo (es una copia), los comandos sí preguntan
  3. cuando termina (gancho Stop de Claude Code): AXIOM commitea lo que quedó suelto, corre las pruebas (10 min máx.)
     y arma el resumen del diff
  4. te llega con botones: ✅ Integrar (solo si las pruebas pasaron y no toca archivos protegidos) · 📄 Diff · 🗑 Descartar
Integrar = merge --no-ff en la rama de donde salió, con el repositorio principal limpio. Descartar = borra la copia y
la rama. Solo para carpetas que son repositorios git."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Annotated

from axiom.herramientas import herramienta
from axiom.secretos import ocultar

PROTEGIDOS = (".env", "config/centinela.yaml", "config/ajustes.yaml", "data/", "tools/claude_hook.py", ".gitignore")
PRUEBAS_S = 600
ESTADOS = {"trabajando": "🛠️ Claude trabajando", "probando": "🧪 probando", "listo": "📋 listo para revisar",
           "integrado": "✅ integrado", "descartado": "🗑 descartado", "error": "⚠️ error"}
REGLAS = ("\n\n[Laboratorio de AXIOM] Trabajas en una COPIA AISLADA de {repo} (rama {rama}): la versión estable no se "
          "toca hasta que el usuario lo apruebe. Reglas: no modifiques .env, claves, config/ajustes.yaml, "
          "config/centinela.yaml, tools/claude_hook.py ni la carpeta data/. Cuando termines, corre las pruebas del "
          "proyecto y haz commit de tus cambios en esta rama con un mensaje claro.")


def git(carpeta, *args, espera: float = 120) -> str:
    r = subprocess.run(["git", "-C", str(carpeta), "-c", "user.name=AXIOM", "-c", "user.email=axiom@local", *args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=espera,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise ValueError(f"git {' '.join(args[:2])}: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout.strip()


def _misma(a, b) -> bool:
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
    except OSError:
        return False


class Laboratorio:
    def __init__(self, ruta: Path, claude=None, avisar=None, raiz: Path | None = None):
        """claude: axiom.claude_code.ClaudeCode. avisar(texto, botones): Telegram y el HUD. raiz: AXIOM (el proyecto por
        defecto)."""
        self.ruta, self._claude, self._avisar = Path(ruta), claude, avisar
        self.raiz = Path(raiz) if raiz else Path(__file__).resolve().parents[1]
        try:
            self.labs: list[dict] = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.labs = []
        self._candado = threading.Lock()

    def _guardar(self) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.ruta.write_text(json.dumps(self.labs[-40:], ensure_ascii=False, indent=1), encoding="utf-8")

    def buscar(self, cual: str | int = "") -> dict:
        cual = str(cual).strip().lower()
        if not cual:
            vivos = [x for x in self.labs if x["estado"] in ("trabajando", "probando", "listo")]
            if not vivos:
                raise ValueError("No hay laboratorios abiertos.")
            return vivos[-1]
        for lab in self.labs:
            if lab["id"] == cual:
                return lab
        if cual.isdigit() and 1 <= int(cual) <= len(self.labs):
            return self.labs[int(cual) - 1]
        raise ValueError(f"No existe el laboratorio «{cual}».")

    def proyecto(self, nombre: str = "") -> Path:
        carpeta = self.raiz if not nombre.strip() else self._claude.carpeta_para(nombre)
        try:
            return Path(git(carpeta, "rev-parse", "--show-toplevel"))
        except (ValueError, OSError):
            raise ValueError(f"{carpeta} no es un repositorio git: el laboratorio trabaja con ramas (haz «git init» "
                             "primero).") from None

    # ---------- abrir ----------

    def abrir(self, pedido: str, proyecto: str = "") -> str:
        if not pedido.strip():
            raise ValueError("¿Qué quieres que haga Claude en el laboratorio?")
        repo = self.proyecto(proyecto)
        rama_base, base = git(repo, "rev-parse", "--abbrev-ref", "HEAD"), git(repo, "rev-parse", "HEAD")
        with self._candado:
            lid = f"lab{1 + max((int(x['id'][3:]) for x in self.labs), default=0)}"
            rama = f"lab/{lid}-{time.strftime('%m%d-%H%M')}"
            copia = repo.parent / f"{repo.name}-lab" / lid
            git(repo, "worktree", "add", "-b", rama, str(copia), base)
            lab = {"id": lid, "pedido": pedido.strip(), "repo": str(repo), "rama": rama, "rama_base": rama_base,
                   "base": base, "ruta": str(copia), "estado": "trabajando", "creado": time.time()}
            self.labs.append(lab)
            self._guardar()
        texto = self._claude.abrir(str(copia), pedido.strip() + REGLAS.format(repo=repo.name, rama=rama),
                                   via="laboratorio", extra=["--permission-mode", "acceptEdits"])
        return (f"🧪 Laboratorio {lid}: copia aislada de {repo.name} en la rama {rama}; la versión estable no se toca. "
                f"{texto.split(' Lo que mandes')[0]} Cuando Claude termine corro las pruebas y te mando el diff.")

    def observar(self, evento: str, s) -> None:
        """Hilo de Claude Code: una sesión de laboratorio terminó -> pruebas y diff (en otro hilo: tardan)."""
        if evento != "termino" or not getattr(s, "cwd", ""):
            return
        lab = next((x for x in self.labs if x["estado"] == "trabajando" and _misma(x["ruta"], s.cwd)), None)
        if lab:
            threading.Thread(target=self.revisar, args=(lab["id"],), daemon=True, name=f"lab-{lab['id']}").start()

    # ---------- revisar: commit, pruebas y diff ----------

    def revisar(self, lid: str) -> str:
        lab = self.buscar(lid)
        lab["estado"] = "probando"
        self._guardar()
        try:
            copia = Path(lab["ruta"])
            if git(copia, "status", "--porcelain"):  # lo que Claude dejó sin commit
                git(copia, "add", "-A")
                git(copia, "commit", "-q", "-m", f"Laboratorio {lab['id']}: {lab['pedido'][:60]}")
            rango = f"{lab['base']}..{lab['rama']}"
            lab["archivos"] = git(lab["repo"], "diff", "--name-only", rango).splitlines()
            lab["stat"] = git(lab["repo"], "diff", "--shortstat", rango)
            lab["protegidos"] = [a for a in lab["archivos"] if any(a == p or a.startswith(p) for p in PROTEGIDOS)]
            lab["pruebas_ok"], lab["pruebas"] = self.pruebas(copia, Path(lab["repo"]))
            lab["estado"] = "listo"
        except Exception as e:
            lab.update(estado="error", pruebas=str(e)[:300], pruebas_ok=False)
        self._guardar()
        if self._avisar:
            self._avisar(self.informe(lab), self.botones(lab))
        return self.informe(lab)

    @staticmethod
    def pruebas(copia: Path, repo: Path) -> tuple[bool | None, str]:
        """(pasaron, resumen). None = el proyecto no tiene pruebas automáticas."""
        python = repo / ".venv" / "Scripts" / "python.exe"  # la copia no tiene su venv: se usa el del proyecto
        if (copia / "tests").is_dir() or (copia / "pytest.ini").exists():
            comando = [str(python if python.exists() else sys.executable), "-m", "pytest", "-q", "-x",
                       "-p", "no:cacheprovider"]
        elif (copia / "package.json").exists() and '"test"' in (copia / "package.json").read_text(encoding="utf-8"):
            comando = ["npm.cmd" if os.name == "nt" else "npm", "test", "--silent"]
        else:
            return None, "el proyecto no tiene pruebas automáticas"
        inicio = time.monotonic()
        try:
            r = subprocess.run(comando, cwd=copia, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=PRUEBAS_S, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return False, f"las pruebas pasaron el límite de {PRUEBAS_S // 60} min"
        lineas = [x for x in (r.stdout + r.stderr).strip().splitlines() if x.strip()]
        resumen = lineas[-1][:200] if lineas else "(sin salida)"
        fallas = [x for x in lineas if x.startswith(("FAILED", "ERROR"))][:3]
        return r.returncode == 0, f"{resumen} ({time.monotonic() - inicio:.0f} s)" + \
            ("".join(f"\n  {x[:160]}" for x in fallas) if fallas else "")

    def informe(self, lab: dict) -> str:
        lineas = [f"🧪 Laboratorio {lab['id']} · {ESTADOS.get(lab['estado'], lab['estado'])}", f"Pedido: {lab['pedido'][:200]}"]
        if "pruebas_ok" in lab:
            marca = {True: "✅", False: "❌", None: "➖"}[lab["pruebas_ok"]]
            lineas.append(f"Pruebas: {marca} {lab.get('pruebas', '')}")
        if lab.get("archivos") is not None:
            lineas.append(f"Cambios: {lab.get('stat') or 'ninguno'}")
            lineas += [f"  · {a}" for a in lab["archivos"][:12]]
            if len(lab["archivos"]) > 12:
                lineas.append(f"  … y {len(lab['archivos']) - 12} más")
        if lab.get("protegidos"):
            lineas.append(f"⚠️ Toca archivos protegidos ({', '.join(lab['protegidos'])}): no se integra solo; revísalo a mano.")
        return "\n".join(lineas)

    def botones(self, lab: dict):
        if lab["estado"] != "listo":
            return None
        fila = []
        if lab.get("pruebas_ok") is not False and not lab.get("protegidos") and lab.get("archivos"):
            fila.append(("✅ Integrar", f"lb:integrar:{lab['id']}"))
        fila += [("📄 Diff", f"lb:diff:{lab['id']}"), ("🗑 Descartar", f"lb:descartar:{lab['id']}")]
        return [fila]

    def diff(self, cual: str = "", maximo: int = 3500) -> str:
        lab = self.buscar(cual)
        texto = ocultar(git(lab["repo"], "diff", f"{lab['base']}..{lab['rama']}"))
        return (texto[:maximo] + f"\n… (sigue: git diff {lab['base'][:8]}..{lab['rama']})") if len(texto) > maximo \
            else texto or "Sin cambios."

    # ---------- integrar o descartar ----------

    def integrar(self, cual: str = "") -> str:
        lab = self.buscar(cual)
        if lab["estado"] != "listo":
            return f"El laboratorio {lab['id']} no está listo para integrar ({ESTADOS.get(lab['estado'])})."
        if lab.get("pruebas_ok") is False:
            return "Las pruebas no pasaron: no lo integro. Pídele a Claude que lo arregle o descártalo."
        if lab.get("protegidos"):
            return "Toca archivos protegidos: integrarlo es a mano (git merge), después de revisarlo."
        if not lab.get("archivos"):
            return "No hay cambios que integrar."
        repo = lab["repo"]
        if git(repo, "status", "--porcelain", "--untracked-files=no"):
            return f"{repo} tiene cambios sin guardar: guárdalos (commit) antes de integrar."
        if git(repo, "rev-parse", "--abbrev-ref", "HEAD") != lab["rama_base"]:
            return f"{repo} no está en la rama {lab['rama_base']}: vuelve a ella antes de integrar."
        git(repo, "merge", "--no-ff", "-m", f"Laboratorio {lab['id']}: {lab['pedido'][:70]}", lab["rama"])
        self._limpiar(lab)
        lab["estado"] = "integrado"
        self._guardar()
        return f"✅ Integré el laboratorio {lab['id']} en {lab['rama_base']} ({lab.get('stat', '')}). Reinicia lo que corresponda."

    def descartar(self, cual: str = "") -> str:
        lab = self.buscar(cual)
        if lab["estado"] in ("integrado", "descartado"):
            return f"El laboratorio {lab['id']} ya estaba {ESTADOS[lab['estado']]}."
        self._limpiar(lab, forzar=True)
        lab["estado"] = "descartado"
        self._guardar()
        return f"🗑 Descarté el laboratorio {lab['id']}: borré la copia y la rama; la versión estable quedó igual."

    def _limpiar(self, lab: dict, forzar: bool = False) -> None:
        """La copia se borra con --force (las pruebas dejan __pycache__ sin seguimiento; lo que importa ya está en la
        rama). La rama: -d si ya se integró (git se niega si no), -D al descartar."""
        for args in (["worktree", "remove", "--force", lab["ruta"]], ["branch", "-D" if forzar else "-d", lab["rama"]]):
            try:
                git(lab["repo"], *args)
            except ValueError:  # ya no estaba (la borraste a mano): sigue con lo demás
                pass

    def lista(self) -> str:
        if not self.labs:
            return "No hay laboratorios. Ejemplo: «en el laboratorio: agrega una prueba para el revisor»."
        return "\n".join(f"{n}. {x['id']} · {ESTADOS.get(x['estado'], x['estado'])} · {Path(x['repo']).name} · "
                         f"{x['pedido'][:70]}" for n, x in enumerate(self.labs, 1))

    # ---------- herramientas ----------

    @herramienta(riesgo="vigilar")
    def laboratorio(self, pedido: Annotated[str, "Qué tiene que hacer Claude Code (arreglar, agregar, probar…)"],
                    proyecto: Annotated[str, "Carpeta o nombre del proyecto (repositorio git); vacío = AXIOM"] = "") -> str:
        """Cambios de código en una copia aislada: Claude Code trabaja en una rama aparte, AXIOM corre las pruebas y
        le muestra el diff al usuario para que decida si se integra. La versión estable no se toca sin su aprobación."""
        return self.abrir(pedido, proyecto)

    @herramienta(riesgo="seguro")
    def laboratorios(self) -> str:
        """Los laboratorios de código con su estado (trabajando, probando, listo para revisar, integrado…)."""
        return self.lista()

    @herramienta(riesgo="seguro")
    def diff_laboratorio(self, laboratorio: Annotated[str, "Número o id (lab2); vacío = el último abierto"] = "") -> str:
        """El diff de un laboratorio (lo que cambió Claude), para revisarlo."""
        return self.diff(laboratorio)

    @herramienta(riesgo="preguntar")
    def integrar_laboratorio(self, laboratorio: Annotated[str, "Número o id (lab2); vacío = el último abierto"] = "") -> str:
        """Integra a la versión estable lo hecho en un laboratorio (solo si las pruebas pasaron)."""
        return self.integrar(laboratorio)

    @herramienta(riesgo="preguntar")
    def descartar_laboratorio(self, laboratorio: Annotated[str, "Número o id (lab2); vacío = el último abierto"] = "") -> str:
        """Descarta un laboratorio: borra la copia y la rama; la versión estable queda igual."""
        return self.descartar(laboratorio)
