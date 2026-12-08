# Conrad — Asistente personal de IA 24/7 en un portátil viejo

Conrad es mi asistente personal de IA, montado sobre un portátil antiguo de no más de 200 € (Medion) con Debian 13. Lo uso desde Telegram (texto y notas de voz), puede consultar y gestionar mi Google Calendar y Google Tasks, y mantiene memoria persistente en archivos Markdown.

Este proyecto lo monté como laboratorio personal para aprender integrando piezas reales: Linux, servicios, bots, APIs, MCP, modelos LLM y automatización.

> Proyecto personal / portfolio. No incluye secretos ni datos personales.

## Qué hace

- **Chat por Telegram**: hablo con Conrad desde el móvil.
- **Notas de voz**: envío un audio por Telegram, se transcribe con Groq Whisper y Conrad responde.
- **Google Calendar y Google Tasks**: consulta, crea, modifica y elimina eventos/tareas (con confirmación antes de cambios).
- **Memoria persistente**: contexto guardado en archivos Markdown dentro de la configuración de opencode.
- **Acceso web**: interfaz web de opencode accesible por túnel SSH.
- **24/7 en hardware modesto**: corre en un Celeron N3060 con 4 GB de RAM usando servicios `systemd --user`.

## Arquitectura

```mermaid
flowchart LR
    U[Usuario en Telegram] -->|Texto / Nota de voz| TG[Telegram Bot API]
    TG --> BOT[Bot Python en Medion]
    BOT -->|Audio| GROQ[Groq Whisper API]
    GROQ -->|Texto transcrito| BOT
    BOT -->|POST /session/:id/message| OC[opencode serve localhost:4096]
    OC --> AG[Agente Conrad]
    AG --> MEM[Memoria Markdown]
    AG --> MCP[MCP Google Calendar/Tasks]
    MCP --> GCAL[Google Calendar API]
    MCP --> GTASKS[Google Tasks API]
    OC --> LLM[Modelo LLM configurado]
    U2[Usuario en navegador] -->|SSH tunnel| WEB[opencode Web UI]
    WEB --> OC
```

## Stack

- **Hardware:** Medion S4219 (Intel Celeron N3060, 2 núcleos, 4 GB RAM, 64 GB eMMC)
- **SO:** Debian 13 (modo texto, sin escritorio)
- **Orquestador/agente:** [opencode](https://opencode.ai/) (`opencode serve`)
- **Red privada:** Tailscale + SSH
- **Bot:** Python 3 (long polling, sin librerías externas)
- **Voz a texto:** Groq Whisper (`whisper-large-v3-turbo`)
- **Calendario/Tareas:** Google Calendar API + Google Tasks API mediante MCP
- **MCP server:** [google-mcp-server](https://github.com/garretpatten/google-mcp-server)
- **Modelo LLM:** configurable por variables de entorno (ej. `opencode/big-pickle`)

## Estructura recomendada del repo

```text
.
├── README.md
├── bot/
│   └── telegram_bot_medion.py
├── config/
│   ├── conrad-telegram.env.example
│   ├── opencode.jsonc.example
│   └── systemd/
│       ├── conrad-telegram.service.example
│       ├── opencode-serve.service.example
│       └── dashboard-medion.service.example
├── agent/
│   └── asistente-calendario.md.example
└── docs/
    └── setup.md
```

## Requisitos

- Un equipo Linux siempre encendido (vale un mini PC o portátil viejo).
- Python 3.
- Node.js 24+ (para el MCP de Google usado en este montaje).
- Cuenta de Telegram y bot creado con [@BotFather](https://t.me/BotFather).
- API key de Groq (para voz).
- Proyecto en Google Cloud con OAuth (para Calendar/Tasks).
- opencode instalado y configurado.

## Configuración (resumen)

### 1. Instalar opencode y copiar la configuración

```bash
# Ejemplo: comprobar opencode
opencode --version

# Levantar servidor local
opencode serve --hostname 127.0.0.1 --port 4096
```

La configuración de agentes vive en `~/.config/opencode/agent/`.

### 2. Bot de Telegram

Crear `~/.config/conrad-telegram.env`:

```env
TELEGRAM_BOT_TOKEN=tu_token
ALLOWED_CHAT_IDS=tu_chat_id
OPENCODE_URL=http://127.0.0.1:4096
OPENCODE_AGENT=conrad
OPENCODE_MODEL=opencode/big-pickle

# Voz (opcional)
GROQ_API_KEY=tu_api_key
GROQ_WHISPER_MODEL=whisper-large-v3-turbo
```

Ejecutar:

```bash
python3 ~/conrad-telegram/telegram_bot_medion.py
```

Comandos útiles del bot:
- `/start` iniciar
- `/reset` nueva conversación
- `/health` comprobar opencode
- `/id` ver chat_id

### 3. Voz (Groq Whisper)

1. Crear API key en Groq.
2. Guardarla en `GROQ_API_KEY`.
3. Reiniciar el bot.

Flujo:
1. Telegram envía la nota de voz.
2. El bot descarga el audio.
3. Groq Whisper lo transcribe.
4. El texto se envía a opencode como mensaje normal.

### 4. Google Calendar + Google Tasks (MCP)

1. En Google Cloud Console, crear proyecto y activar:
   - Google Calendar API
   - Google Tasks API
2. Configurar pantalla OAuth y añadir tu cuenta como usuario de prueba.
3. Crear credencial OAuth tipo "App de escritorio".
4. Instalar y compilar el MCP server.
5. Autorizar la cuenta y guardar el refresh token en `.env` del MCP.
6. Añadir el MCP en `opencode.jsonc`.

Ejemplo (sanitizado):

```jsonc
{
  "mcp": {
    "google": {
      "type": "local",
      "command": ["/ruta/a/node", "/ruta/a/google-mcp-server/dist/index.js"],
      "enabled": true
    }
  }
}
```

### 5. Servicios systemd (usuario)

Habilitar linger para que arranquen tras reiniciar:

```bash
sudo loginctl enable-linger <usuario>
```

Ejemplo de servicio para el bot:

```ini
[Unit]
Description=Conrad Telegram bot (opencode bridge)
After=network-online.target opencode-serve.service
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=%h/conrad-telegram
EnvironmentFile=%h/.config/conrad-telegram.env
ExecStart=/usr/bin/python3 %h/conrad-telegram/telegram_bot_medion.py
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
```

Comandos:

```bash
systemctl --user daemon-reload
systemctl --user enable --now conrad-telegram.service
systemctl --user status conrad-telegram.service --no-pager
```

## Seguridad

- **No subas secretos**: `.env`, tokens de Telegram, API keys, `auth.json`, refresh tokens.
- **Restringe el bot** con `ALLOWED_CHAT_IDS`.
- **No expongas `opencode serve` a internet** directamente; úsalo en `127.0.0.1` + túnel SSH/Tailscale.
- **Revisa permisos** de herramientas/comandos en opencode.
- **Rota credenciales** si se exponen.
- **No publiques datos personales** (memoria, calendario real, chat IDs, IPs privadas).

## Problemas reales que tuve que resolver

- **Modelo LLM saturado/cuota**: el bot parecía "colgado", pero el problema era el proveedor/modelo. Solución: cambiar a un modelo estable.
- **Bot bloqueado por permisos**: opencode pedía aprobación para comandos de lectura de memoria y Telegram no podía aprobarlos. Solución: permitir comandos seguros (`sed`, `date`, etc.).
- **Notas de voz `.oga`**: Groq rechazaba la extensión. Solución: renombrar a `.ogg` al enviar a transcripción.
- **Errores 403 al transcribir**: faltaban cabeceras HTTP adecuadas. Solución: añadir `User-Agent`/`Accept`.
- **Servicios tras reinicio**: no arrancaban por ser servicios de usuario. Solución: `loginctl enable-linger`.

## Próximos pasos

- [ ] Añadir más agentes especializados (fitness, inglés, empleo).
- [ ] Backup privado de la memoria en git.
- [ ] Mejorar observabilidad (logs/métricas simples).
- [ ] Añadir tests básicos al bot.
- [ ] Documentar despliegue completo paso a paso.

## Aviso

Este repositorio es un proyecto personal de aprendizaje. Antes de usarlo, revisa la seguridad, los permisos y los costes/cuotas de las APIs que conectes.

## Licencia

Este proyecto está bajo licencia **MIT**. Consulta el archivo `LICENSE` para más detalles.
