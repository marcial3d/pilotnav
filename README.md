# PilotNav

**Smooth, analog 3D navigation in Blender with the XPPen Pilot Pro joystick.**
*Navegación 3D analógica y suave en Blender con el joystick del XPPen Pilot Pro.* ([Español abajo](#español).)

> Version 0.9.1 · Blender 4.2 or later · Windows 64-bit and macOS (beta) ·
> USB or Bluetooth · works alongside XPPen's PilotController. By [Marcial3D](https://marcial3d.com).

## What it does

The Pilot Pro's joystick is analog: it reports a continuous position many
times a second. XPPen's PilotController turns that into one "click" per
direction, except in DaVinci Resolve. PilotNav reads the continuous signal and
uses it for proportional orbit, pan and zoom in Blender's 3D viewport, the way a
3D mouse works: a small push moves the view slowly, a full push moves it fast.

## Install

1. Download the zip for your computer. Each one works in Blender 4.2 to 5.x:
   - Windows (64-bit): `pilotnav-0.9.1-windows.zip`
   - Mac: `pilotnav-0.9.1-macos.zip`, for Apple Silicon (M1 or later) and Intel
     Macs from 2016 on (Blender 4 needs at least an Intel Skylake GPU on macOS;
     Blender 5 runs on Apple Silicon only)
2. In Blender: *Edit → Preferences → Add-ons → ▾ (top right) → Install from Disk…*
   and pick the zip. Nothing else needs installing: the extension carries its
   own libraries.
3. Connect the Pilot Pro by USB-C or Bluetooth. In the 3D View
   press **N** and open the **PilotNav** tab. It should say *Pilot Pro · USB* or
   *· Bluetooth*. On macOS, the first time you use Bluetooth macOS asks
   *"PilotNav would like to use Bluetooth"*: choose **Allow**. If you said no,
   turn PilotNav on in *System Settings → Privacy & Security → Bluetooth*. If
   Blender asks for *Input Monitoring* permission, allow it there too.
4. In PilotController, use the PilotNav Blender preset (see
   [PilotController preset](#pilotcontroller-preset)), so both programs don't react
   to the same controls.

## Controls

| Control | Action |
|---|---|
| Joystick | Orbit |
| Hold the joystick's OK button + joystick | Pan (like Pilot Run in DaVinci Resolve); letting go returns to the mode you were in |
| Large knob | Zoom, eased in smoothly (clockwise zooms in) |
| Small knob | Roll |
| Click the small knob | Show/hide the sidebar, like N |
| Press the whole joystick | Switch Object / Camera navigation style |
| Double-click theme button A / B / C / D | Object / Edit / Sculpt / Texture Paint mode, while PilotController switches its sub-theme on the same double click |
| Big dial | Set by the PilotController preset: frames, or brush size in Sculpt |

**Object** style (default) follows the 3D mouse standard: you hold the scene,
so it moves the way you push. **Camera** style reverses everything at once.

PilotNav only acts while Blender is the active window, since the Pilot Pro
drives whichever program is in front. With several 3D viewports it moves the one
under the mouse (on Windows; on macOS, the one moved last, else the largest). If *Lock Camera to View* is on in camera view, it flies the
camera instead of leaving the camera view.

### Walk and Fly

Pick **Walk** or **Fly** in the panel to start Blender's own Walk or Fly
navigation (the same as *Shift+`*, which PilotNav also recognizes). The Pilot Pro
in one hand moves you, the mouse or pen in the other looks around:

| Control | In Walk / Fly |
|---|---|
| Joystick | Push away to go forward, pull back to reverse, left and right strafe. Walk stays level; Fly goes where you look |
| Large knob | Rise and sink, smoothly: keep turning to keep rising, like holding the stick |
| Small knob | Speed (each click ×1.25; the base is Blender's *Walk Speed* preference). It shows at the bottom of the viewport, large and highlighted for a moment after each change |
| Mouse / pen | Look around (Walk) or steer (Fly), as in Blender |
| Click, Enter / Esc, right click | Finish and keep the view / cancel; PilotNav returns to Orbit or Pan |

Blender's keys (WASD, Q/E, Tab for gravity…) keep working alongside.

**Recording a camera flight:** turn on **Rec** (the record button next to the
modes; its center turns red when armed, and the whole button while recording), then pick Walk or Fly. PilotNav looks through the scene camera, plays the
animation from the current frame (from the start if the playhead is at the end)
and keys the camera on every frame; the panel shows *Recording the camera*.
Finishing Walk/Fly, or playback reaching the end, ends the take and stops
playback. A new take records over the frames it passes through. Rec stays armed
until you turn it off.

Blender's own Walk/Fly don't record by themselves (not even with Auto Keying), so
PilotNav does it. Playing in camera view with Auto Keying on also records,
including flights started with *Shift+`*, and Orbit/Pan moves with *Lock Camera
to View*. Walk/Fly in camera view move the camera itself: Esc or right click
puts it back, and Ctrl+Z undoes a take. Needs Blender 4.4 or later.

## The PilotNav panel

At the top: Start/Stop, the Orbit / Pan / Walk / Fly mode, the Object / Camera style
with a **Level View** button (removes any roll), and the connection status and
the Pilot Pro's battery on the same line (it appears a few seconds after
connecting; the icon turns to a warning at 15% or less).

- **Input**: *Pilot Pro* (the device) or *Simulated* (a demo motion, to see how it
  feels without the hardware).
- **OK Menu**: each short tap on OK opens or closes a PilotController menu that
  stays open until the next tap. *Hidden* (default) keeps it invisible and
  click-through while Blender is in front; *Original* leaves it alone. See
  [Notes](#notes).
- **Settings** (folded): button assignment, navigation FPS, dead zone, response
  curve, smoothing, speeds, knob swap and axis inversion.

**Assigning buttons:** in *Settings → Buttons*, click **Assign** next to a
function (Hold to Pan, Sidebar, Object/Camera) and press the Pilot Pro button
you want; **X** leaves the function without a button. A button does one
function at a time.

**Theme buttons A–D** can open other modes, or nothing, in *Edit → Preferences →
Add-ons → PilotNav*.

**Hot GPU?** Lower *Navigation FPS* from 60 to 30. The view moves at the same
speed, in fewer steps.

## PilotController preset

PilotController and PilotNav read the Pilot Pro at the same time, so the Blender
preset in PilotController must leave the joystick and the small and large knobs
empty, the way XPPen's own DaVinci Resolve preset does in its "Color" theme.
`presets/make_blender_preset.py` converts an existing preset; it never changes
the input file:

```
python presets/make_blender_preset.py "3. Blender.json" "Blender (PilotNav).json" "Blender (PilotNav)" --lang en
```

`presets/Blender (PilotNav).json` is the ready-made English preset. PilotController
names an imported preset after its file name.

It empties those controls in every theme, moves whatever was on the joystick
directions to the cross buttons (and lists what they had), sets the big dial to
step frames (or to size the brush with `[` / `]` in Sculpt themes), puts G / R / S
on the cross buttons of the Object and Edit themes the way they sit on the
keyboard (up R, left S, right G, down the Snap pie), and renames
the fourth theme to "Texture M". PilotController matches presets to programs by
the full path of `blender.exe` (a bare `blender.exe` matches nothing; tested
with PilotController 1.0.66): use `--binding` for another Blender version or
install folder, or change it in PilotController after importing. PilotController ignores the
preset's menu setting on import.

### macOS (beta)

`presets/Blender (PilotNav) Mac.json` is the same theme in PilotController's
macOS format, bound to `/Applications/Blender.app`. Like the Windows preset, it
leaves the joystick and both knobs to PilotNav. Use `--binding` for a Blender
installed elsewhere. For a Mac without PilotNav, `--stepped` gives the stick and
knobs stepped navigation with Blender's numpad keys instead: the stick orbits in
15° steps, the large knob zooms and the small knob rolls. It is built from the
Windows preset with:

```
python presets/make_mac_preset.py "Blender (PilotNav).json" "Blender (PilotNav) Mac.json"
```

PilotController for Mac 1.1.0 needs macOS 13 Ventura or later; on macOS 11 or
12, use PilotController 1.0.66 for Mac. On macOS, PilotNav opens the Pilot Pro in
shared mode so PilotController keeps working. Hiding the OK menu is Windows only,
so on a Mac PilotController's menu still appears on each short tap of OK.

**Bluetooth on macOS.** Blender for Mac has no Bluetooth permission of its own,
and macOS stops any app that uses Bluetooth without one. So the macOS zip
carries a small helper, `macos/PilotNav.app` (Intel and Apple Silicon in one
file, about 300 KB), that PilotNav starts and stops by itself: it has its own
Bluetooth permission, reads the Pilot Pro over Bluetooth and passes every
report to PilotNav on this computer only (a local UDP socket). There is
nothing else to install. Its source is in `macos_bt/`; `macos_bt/build.sh`
builds it on a Mac.

Tested on a MacBook Air 2017 (Intel) with macOS 15 Sequoia, PilotController
1.1.0 and the Pilot Pro over USB and Bluetooth:
- Reading the device and sharing it with PilotController.
- Bluetooth from the installed macOS zip (downloaded with macOS's internet
  mark): stick, knobs, dial, buttons, theme buttons and battery.
- All 50 headless tests, in Blender 4.5.
- Viewport navigation and directions, the panel and every preset button, in
  Blender 3.6.

That last test ran in a test copy for Blender 3.6, because Blender 4 on macOS
needs a Metal 2.2 GPU (Intel Skylake or newer, or Apple Silicon) and the test
Mac's Broadwell GPU is one generation older; OpenCore can't change that. Walk and Fly were not checked
there, since that test copy can't detect them. The macOS zip has not
been run on Apple Silicon yet. Reports are welcome.

## Notes

- **The OK menu.** PilotController has no setting to turn it off, so PilotNav
  makes its windows transparent while Blender is in front. The menu only draws:
  PilotController's log shows it runs no command. The first press after
  PilotController starts may still flash it once while PilotNav learns which
  window it is. It is restored in other programs and when Blender quits. If
  Blender crashes while it is hidden, the next PilotNav start repairs it, or
  restart PilotController.
- **Unofficial.** The device protocol was worked out by observation, not from
  XPPen documentation. A PilotController or firmware update could change it.
  Tested with PilotController 1.0.66 and 1.1.0 on Windows, 1.1.0 on macOS, and
  firmware G1.0.0BTKSJ 2025-11-04.
- **Platform.** Windows, and macOS in beta, both over USB or Bluetooth. Hiding
  the OK menu uses Windows APIs, so it is Windows only. Linux is on the
  roadmap.

## For developers

### Standalone bridge and UDP input

`bridge/pilot_bridge.py` reads the Pilot Pro and sends PilotNav's UDP packets,
for other programs or to see what the device sends (`--show`). It needs Python 3
with `hidapi`, plus `bleak` for Bluetooth on Windows: `pip install hidapi bleak`.
On Windows, `Iniciar PilotNav.bat` runs it from `%USERPROFILE%\.pilotnav\venv`.

Any program can drive PilotNav: in the add-on preferences turn on *Advanced →
Show UDP Input* and choose *UDP* as Input, then send JSON to `127.0.0.1:52790`
about 100 times a second:

```json
{"x": 0.42, "y": -0.10, "zoom": 0, "roll": 0, "frame": 0, "mode": "PAN", "actions": ["TOGGLE_STYLE"]}
```

`x`, `y` in [-1, 1], right and up positive. `zoom`, `roll`, `frame` are optional
dial ticks; `mode` (ORBIT, PAN, WALK, FLY) and `actions` (TOGGLE_STYLE,
TOGGLE_SIDEBAR, THEME:A…D, SET_MODE:SCULPT…) are optional. If packets stop for
0.25 s the view stops.

### Device protocol

USB: vendor HID interface MI_02, usage page 0xFF0A. Bluetooth: GATT service
FFE0, characteristic 0003. Same reports on both:

| Report bytes | Meaning |
|---|---|
| `02 f3 01 01 XX XX YY YY` | stick, int16 little endian, ±511, ~100–140 Hz while held, Y down positive |
| `02 f3 02 DD NN 01` | dial `NN` (1 large knob, 2 small knob, 4 big dial) one step, `DD` 1 or 2 for direction |
| `02 f3 03 01 B4..B11` / `02 f3 03 00` | buttons down (little-endian bitmask: stick OK `0x10`, whole joystick press `0x20`, small knob press `0x1000000`) / all up |
| `02 f3 03 04 NN` | theme button double-clicked: A `01`, B `04`, C `08`, D `02` |
| `02 f2 01 NN 01 PP` | heartbeat every ~10 s, `PP` battery % |

### Tests

```
blender -b --factory-startup --python tests/test_headless.py
```

### Build

```
python build.py "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
```

Writes two zips to `dist/`: `pilotnav-<version>-windows.zip` and
`pilotnav-<version>-macos.zip` (Intel and Apple Silicon in one; Blender installs
only the libraries that fit the Mac). Each carries only its own system's files:
the Windows Bluetooth libraries, or the macOS Bluetooth helper app, which must be
built first with `macos_bt/build.sh` on a Mac. Both are validated with Blender.

## Roadmap

- Linux (USB at least).
- Unreal Editor plugin using the same device code.

## Support

PilotNav is free. If it helps your work, you can support its development with a
donation through [PayPal](https://paypal.me/marcial3d) (or the **Sponsor**
button on GitHub). More tools at [marcial3d.com](https://marcial3d.com).
Questions and bug reports:
[GitHub Issues](https://github.com/marcial3d/pilotnav/issues) or
pilotnav@marcial3d.com.

## License

Copyright © 2026 Marcial3D. GPL-3.0-or-later (see `LICENSE`), as required for
Blender add-ons.

PilotNav is an independent community project. It is not affiliated with or
endorsed by XPPen, Blender, or 3Dconnexion. XPPen and Pilot Pro are trademarks of
their owners.

---

## Español

**Navegación 3D analógica y suave en Blender con el joystick del XPPen Pilot Pro.**
Versión 0.9.1 · Blender 4.2 o superior · Windows 64 bits y macOS (beta) · USB o
Bluetooth · funciona junto con PilotController de XPPen.

**¿Qué hace?** El joystick del Pilot Pro es analógico, pero PilotController lo
convierte en un «clic» por dirección (salvo en DaVinci Resolve). PilotNav usa la
señal continua para orbitar, desplazar y hacer zoom de forma proporcional, como
un ratón 3D.

**Instalación:** en Blender, *Editar → Preferencias → Complementos → ▾ → Instalar
desde disco* y elige el zip de tu equipo, que sirve en Blender 4.2 a 5.x:
`pilotnav-0.9.1-windows.zip` (Windows de 64 bits) o `pilotnav-0.9.1-macos.zip`
(Mac M1 o posterior, y Mac Intel de 2016 o posterior: en macOS, Blender 4
necesita al menos una gráfica Intel Skylake y Blender 5 solo funciona en chip M). Si macOS pide el permiso de
*Monitorización de entrada* para Blender, actívalo en *Ajustes del Sistema →
Privacidad y seguridad*. Conecta el Pilot Pro por USB-C (o
Bluetooth), pulsa **N** en la vista 3D y abre la pestaña **PilotNav**. No hace
falta instalar nada más. En PilotController usa el perfil de Blender para
PilotNav (ver *PilotController preset* arriba).

**Controles:**

| Control | Acción |
|---|---|
| Joystick | Orbitar |
| Mantener OK + joystick | Pan, como Pilot Run en DaVinci; al soltar vuelve al modo en que estabas |
| Perilla grande | Zoom suave |
| Perilla pequeña | Roll |
| Clic en la perilla pequeña | Barra lateral (N) |
| Presionar el joystick completo | Cambiar entre Objeto y Cámara |
| Doble clic en A / B / C / D | Modo Object / Edit / Sculpt / Texture Paint, junto con el sub-tema de PilotController |
| Dial grande | Lo define el perfil de PilotController: frames, o tamaño del pincel en Sculpt |

PilotNav solo actúa con Blender al frente. Con varios visores 3D mueve el que
está bajo el ratón (en Windows; en macOS, el último que moviste o el más grande), y con *Lock Camera to View* activo mueve la cámara.

**Walk y Fly:** elige **Walk** o **Fly** en el panel para iniciar la navegación
Walk o Fly de Blender (lo mismo que *Shift+ñ*, que PilotNav también reconoce). El
Pilot Pro en una mano te mueve y el ratón o el lápiz en la otra mira:

| Control | En Walk / Fly |
|---|---|
| Joystick | Empujar hacia adelante avanza, hacia atrás retrocede, izquierda y derecha se desplazan de lado. Walk se mantiene nivelado; Fly va hacia donde miras |
| Perilla grande | Subir y bajar, de forma continua: sigue girando para seguir subiendo, como con la palanca |
| Perilla pequeña | Velocidad (cada clic ×1.25; la base es *Walk Speed* en las preferencias de Blender). Se muestra abajo en el visor, grande y resaltada un momento después de cada cambio |
| Ratón / lápiz | Mirar (Walk) o dirigir (Fly), como en Blender |
| Clic, Enter / Esc, clic derecho | Terminar conservando la vista / cancelar; PilotNav vuelve a Orbit o Pan |

Las teclas de Blender (WASD, Q/E, Tab para la gravedad…) siguen funcionando.

**Grabar un vuelo de cámara:** activa **Rec** (el botón de grabar junto a los
modos; su centro se pone rojo al activarlo y todo el botón mientras graba) y elige Walk o Fly. PilotNav mira por la cámara de la escena, reproduce
desde el frame actual (desde el inicio si estabas al final) y pone keyframes a la
cámara en cada frame; el panel muestra *Recording the camera*. Al terminar Walk/Fly
o al llegar al final de la animación, la toma termina y se detiene la
reproducción. Una toma nueva graba encima de los frames que recorre. Rec queda
activo hasta que lo apagues.

El Walk/Fly de Blender no graba por sí solo (ni con Auto Keying), por eso lo hace
PilotNav. Reproducir en vista de cámara con Auto Keying también graba, incluso
con *Shift+ñ*, y con *Lock Camera to View* graba Orbit y Pan. En vista de cámara,
Walk/Fly mueven la cámara de verdad: Esc o clic derecho la devuelven y Ctrl+Z
deshace una toma. Requiere Blender 4.4 o superior.

**Panel:** *Input* (Pilot Pro o Simulated, para probar sin el dispositivo),
*OK Menu* (Hidden u Original), **Level View** para quitar el roll, el nivel de
batería del Pilot Pro (aparece unos segundos después de conectar y avisa al 15%), y *Settings*
plegado con la asignación de botones (*Assign*: haz clic y presiona el botón del
Pilot Pro), *Navigation FPS* (bájalo a 30 si la GPU se calienta), sensibilidad,
velocidades e inversión de ejes.

**Perfil de PilotController:** el convertidor deja la cruz de Object y Edit
como el teclado: arriba R, izquierda S, derecha G y abajo el menú Snap (Shift+S).

**macOS (beta):** PilotNav funciona en Mac por cable USB o por Bluetooth. La
primera vez que uses Bluetooth, macOS pregunta *"PilotNav quiere usar
Bluetooth"*: elige **Permitir** (si dijiste que no, actívalo en *Ajustes del
Sistema → Privacidad y seguridad → Bluetooth*). Blender para Mac no tiene permiso
de Bluetooth propio, así que el zip de Mac trae una pequeña pieza,
`macos/PilotNav.app`, que PilotNav abre y cierra solo: lee el Pilot Pro por
Bluetooth y le pasa los datos a PilotNav dentro del mismo equipo. No hay que
instalar nada más. El ocultado del menú de OK es solo para Windows: en Mac el
menú de PilotController aparece con cada toque corto en OK. Usa el perfil
`presets/Blender (PilotNav) Mac.json`, que, como en Windows, deja el joystick y
las perillas a PilotNav. PilotController para Mac 1.1.0 necesita macOS 13
Ventura o superior; en macOS 11 o 12 usa PilotController 1.0.66 para Mac. Se probó en un MacBook Air 2017 (Intel) con macOS 15
Sequoia y PilotController 1.1.0: lectura del Pilot Pro por USB y por Bluetooth
(desde el zip instalado), convivencia con PilotController, las 50 pruebas en Blender 4.5, y la navegación, las
direcciones, el panel y todos los botones del perfil en Blender 3.6 (Blender 4
no abre en ese Mac: su gráfica Broadwell es anterior a Skylake). Walk y Fly
no se comprobaron en esa copia de prueba. El zip de Mac aún no
se ha ejecutado en un Mac con chip M: tus comentarios son bienvenidos.

**Menú de OK:** cada toque corto en OK abre o cierra un menú de PilotController.
Con *Hidden*, PilotNav lo vuelve invisible mientras Blender está al frente; en
los demás programas funciona normal. Si Blender se cierra de golpe con el menú
oculto, el siguiente inicio de PilotNav lo repara (o reinicia PilotController).

**No oficial:** el protocolo se descubrió observando el dispositivo. Una
actualización de PilotController o del firmware podría cambiarlo. Probado con
PilotController 1.0.66 y 1.1.0 en Windows, y 1.1.0 en macOS.

Proyecto comunitario independiente, sin relación con XPPen, Blender ni
3Dconnexion. Licencia GPL-3.0 o posterior. © 2026 Marcial3D.

**Apoyo:** PilotNav es gratis. Si te sirve, puedes apoyar su desarrollo con una
donación por [PayPal](https://paypal.me/marcial3d) (o el botón **Sponsor** en
GitHub). Más herramientas en [marcial3d.com](https://marcial3d.com). Preguntas y
reportes de errores:
[GitHub Issues](https://github.com/marcial3d/pilotnav/issues) o
pilotnav@marcial3d.com.
