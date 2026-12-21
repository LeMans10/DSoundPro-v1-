# Diseño: Pulido Quirúrgico UI/UX y Transiciones Fluidas (Enfoque B)

**Fecha:** 2026-12-20  
**Rama objetivo:** `audit/dsoundpro-improvements`  
**Alcance:** Pulido visual quirúrgico conservando la identidad actual de DSoundPro (6 temas de color, botón Play/Pause con acento y visualizador en portada) + nuevas animaciones de transición entre pantallas y micro-interacciones.

---

## 1. Intención y Porqué
DSoundPro ya tiene una base visual sólida, pero en las 4 pantallas que el usuario mira más seguido (**Portada**, **Letra**, **Búsqueda** e **Inicio**) pequeños detalles de jerarquía, espaciado y movimiento pueden elevar la percepción de calidad hacia el estándar de **Spotify / Apple Music** sin perder la personalidad propia de la app.

## 2. Objetivos, No-Objetivos y Anti-Objetivos
- **Objetivos:**
  1. Mover la etiqueta de origen/calidad (`#fs-quality-pill`, ej. `STREAMING HD`) al encabezado superior del reproductor a pantalla completa (`.fs-header-info`), dejando limpia la fila del artista.
  2. Elevar la legibilidad y profundidad de **Letra sincronizada** (tipografía editorial más grande en fullscreen, máscara de desvanecimiento superior/inferior y foco suave en el verso activo).
  3. Limpiar visualmente las **filas de canciones en Búsqueda** (acciones secundarias en `hover`/`focus-within` en PC, feedback táctil y entrada suave de resultados).
  4. Dar mayor profundidad y pulido a la **pantalla de Inicio** (borde especular sutil en `.home-resume-hero`, elevación suave en tarjetas).
  5. Enriquecer las **transiciones entre pantallas y micro-animaciones** (cambio entre vistas principales, transición entre `Portada ↔ Letra ↔ A continuación`, apertura/cierre con resorte del reproductor fullscreen y modales, y escala táctil de la portada al pausar/reproducir).
- **No-Objetivos:** Rediseñar Biblioteca, Descargas, Configuración o cambiar el tema/color de acento de los controles principales.
- **Anti-Objetivos:** Introducir animaciones lentas o pesadas que afecten el rendimiento en Android WebView, romper gestos táctiles existentes o ignorar `prefers-reduced-motion`.

## 3. Enfoques Considerados
1. **Enfoque A (Atmósfera Apple Music + controles blancos/cristal):** Descartado por decisión del usuario para conservar los botones con color de acento y el visualizador actual.
2. **Enfoque B (Pulido quirúrgico conservando estilo actual + transiciones fluidas) — *Elegido*:** Máximo impacto percibido con riesgo mínimo y 100% compatibilidad PC + Android WebView.
3. **Enfoque C (Rediseño integral de toda la app):** Descartado por alcance excesivo en una sola iteración.

## 4. Diseño Detallado por Pantalla

### 4.1 Portada (Fullscreen Player)
- **HTML (`static/index.html`):** Mover `<span class="source-quality-pill" id="fs-quality-pill" hidden></span>` de `.player-sub-row` hacia `.fs-header-info` (debajo de `#fs-album` o junto al kicker), estilizado como micro-pill sutil de alta legibilidad sin recargar la cabecera.
- **CSS (`static/css/styles.css`):**
  - Envolver `.fs-mode-switch` en una cápsula translúcida sutil (`background: rgba(255,255,255,0.06)`, `backdrop-filter: blur(12px)`, `padding: 4px`, `border-radius: 999px`) manteniendo el acento en la pestaña activa.
  - Añadir sombra ambiental de doble capa y escala táctil a `.fs-art-wrap`: cuando el reproductor está pausado, `transform: scale(0.93)` con transición `cubic-bezier(0.22, 1, 0.36, 1)`; al reproducir (`is-playing`), `transform: scale(1)` con sombra elevada.

### 4.2 Letra Sincronizada (Fullscreen & Panel Derecho)
- **CSS (`static/css/styles.css`):**
  - En `.fs-substage .lyrics-container`: tipografía más grande (`clamp(1.22rem, 2.5vw, 1.55rem)`), `letter-spacing: -0.02em`, `gap: 18px`, y máscara de desvanecimiento vertical (`mask-image: linear-gradient(to bottom, transparent 0%, #000 10%, #000 88%, transparent 100%)`).
  - Versos inactivos con profundidad sutil (`opacity: 0.36`, `filter: blur(0.45px)` que se limpia a `blur(0)` en `:hover` y `.active`), y verso activo con transición suave de escala y brillo.

### 4.3 Búsqueda y Filas de Canciones
- **CSS (`static/css/styles.css`):**
  - En escritorio (`@media (hover: hover)`), las acciones secundarias de `.track-row .track-actions` arrancan discretas (`opacity: 0.28`) y pasan a `opacity: 1` en `.track-row:hover`, `.track-row:focus-within` y `.track-row.playing` (en táctil/móvil siguen al 100% visibles).
  - Micro-elevación y borde suave al hacer hover en `.track-row` y tarjetas de resultados, más transición sutil en `.track-thumb`.

### 4.4 Pantalla de Inicio
- **CSS (`static/css/styles.css`):**
  - Refinar `.home-resume-hero` con brillo especular superior sutil (`inset 0 1px 0 rgba(255,255,255,0.14)`), transición suave de elevación al hover y mayor contraste tipográfico.
  - Pulir elevación y sombra de tarjetas de Inicio (`.quick-card`, `.track-card`, `.mix-card`) con transición `cubic-bezier(0.22, 1, 0.36, 1)`.

### 4.5 Transiciones entre Pantallas y Micro-Animaciones
- **CSS (`static/css/styles.css`) + hook mínimo en `static/js/app.js`:**
  - Refinar `.view-tab-enter` y `.subtab-enter` con una entrada más orgánica (`0.3s cubic-bezier(0.22, 1, 0.36, 1)`) y añadir clase de escalonado ligero (`stagger` limitado a las primeras 6 tarjetas/secciones para no ralentizar listas largas).
  - Añadir animación suave al alternar entre `#fs-stage-player` y `#fs-stage-extra` (`Portada ↔ Letra ↔ A continuación`).
  - Suavizar apertura/cierre de `#modal-overlay` / `#modal-card` con `scale(0.96) translateY(8px) -> scale(1) translateY(0)`.
  - Respetar al 100% `@media (prefers-reduced-motion: reduce)` desactivando animaciones y blur extra si el sistema lo pide.

## 5. Restricciones y Verificación
- Mantener 100% Vanilla HTML/CSS/JS sin dependencias nuevas.
- Verificar sintaxis JS (`node --check` / `vm.SourceTextModule`), suite de tests (`unittest discover -s tests -q`) y sincronización limpia con Android (`static/` única fuente de verdad).
