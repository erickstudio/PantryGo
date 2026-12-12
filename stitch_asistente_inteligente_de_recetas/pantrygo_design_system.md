---
name: "PantryGo"
description: "Sistema de diseño editorial luminoso y cálido para un asistente culinario con IA que analiza ingredientes en casa y consulta múltiples APIs de recetas."
---

## Overview

**PantryGo** es un agente culinario inteligente pensado para familias y cocineros cotidianos que buscan aprovechar lo que ya tienen en la nevera sin desperdiciar comida ni tiempo. La interfaz combina la calma editorial de una revista gastronómica contemporánea con la agilidad de una herramienta multimodal (foto, voz, texto y despensa).

La dirección visual parte de una atmósfera luminosa sobre papel cálido, encabezados con serifa ligera de transición en peso regular y tipografía sans funcional para controles, chips de ingredientes y datos de APIs. Las superficies son completamente planas, sin sombras ni cristal esmerilado, separadas mediante aire, lavados pastel suaves en la cabecera y líneas divisorias sutiles de piedra cálida.

## Colors

La paleta se ancla en un fondo de papel cálido (`surface`) y tinta casi negra (`primary` y `on-surface`) para maximizar la legibilidad y el contraste editorial. Los lavados pastel (`wash-peach`, `wash-butter`, `wash-mint`) se reservan exclusivamente para campos atmosféricos en la parte superior y fondos suaves de tarjetas de ingredientes. Los botones principales usan relleno sólido oscuro (`primary`) con texto blanco (`on-primary`).

```yaml
colors:
  primary: "#0D0C0A"
  on-primary: "#FFFFFF"
  primary-container: "#242220"
  on-primary-container: "#F5F3F0"
  secondary: "#84523D"
  on-secondary: "#FFFFFF"
  secondary-container: "#FFEDE7"
  on-secondary-container: "#4E2514"
  tertiary: "#304D3A"
  on-tertiary: "#FFFFFF"
  tertiary-container: "#D7F9DE"
  on-tertiary-container: "#193624"
  surface: "#FBF9F6"
  surface-container-lowest: "#FFFFFF"
  surface-container-low: "#F5F3F0"
  surface-container: "#EFEEEB"
  surface-container-high: "#EAE8E5"
  on-surface: "#1B1C1A"
  on-surface-variant: "#4B4640"
  outline: "#7D766F"
  outline-variant: "#CEC5BD"
  wash-peach: "#FCE9DB"
  wash-butter: "#FDF3DF"
  wash-mint: "#E6F2E9"
  success: "#2E6F40"
  on-success: "#FFFFFF"
  warning: "#8F5B00"
  on-warning: "#FFFFFF"
  error: "#BA1A1A"
  on-error: "#FFFFFF"
```

## Typography

Se utiliza una pareja de dos familias tipográficas: **Gilda Display** (serifa de transición en peso regular, nunca negrita ni cursiva) para títulos principales y encabezados de sección, e **Inter** para texto de lectura, etiquetas de navegación, chips de ingredientes, botones y métricas de APIs.

```yaml
typography:
  display-lg:
    fontFamily: "Gilda Display"
    fontSize: 48px
    fontWeight: 400
    lineHeight: 52px
    letterSpacing: -0.5px
  display-lg-mobile:
    fontFamily: "Gilda Display"
    fontSize: 32px
    fontWeight: 400
    lineHeight: 36px
    letterSpacing: -0.25px
  headline-lg:
    fontFamily: "Gilda Display"
    fontSize: 36px
    fontWeight: 400
    lineHeight: 42px
    letterSpacing: -0.25px
  headline-lg-mobile:
    fontFamily: "Gilda Display"
    fontSize: 28px
    fontWeight: 400
    lineHeight: 34px
    letterSpacing: -0.2px
  headline-md:
    fontFamily: "Gilda Display"
    fontSize: 24px
    fontWeight: 400
    lineHeight: 30px
    letterSpacing: 0px
  title-lg:
    fontFamily: "Inter"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: -0.1px
  title-md:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 22px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-md:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
  label-md:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.2px
  label-sm:
    fontFamily: "Inter"
    fontSize: 11px
    fontWeight: 600
    lineHeight: 14px
    letterSpacing: 0.4px
```

## Layout & Spacing

En escritorio (`1280px`), la aplicación adopta una estructura de barra lateral izquierda persistente (20% del ancho, con navegación, filtros activos de API y resumen de despensa) y un espacio de trabajo principal a la derecha (80% del ancho). En móvil (`390px`), la barra lateral se transforma en una fila superior de chips de filtro y una barra de navegación inferior fija de 4 destinos (`Agente`, `Escáner`, `Recetas`, `Despensa`). Toda la retícula sigue múltiplos estrictos de 4px y 8px.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 48px
  page-margin: 20px
```

## Elevation & Depth

Todas las superficies son planas: cero sombras paralelas y cero efectos de desenfoque o glassmorfismo. La jerarquía visual se construye mediante contraste tonal entre el papel base (`surface`), contenedores suaves (`surface-container-low`), lavados pastel en la zona superior y líneas divisorias finas de `1px` (`outline-variant`) en listas, tablas y paneles laterales.

## Shapes

Se aplican tres radios diferenciados por función: píldora completa (`full`) para botones principales, chips de ingredientes y selectores de API; redondeado medio (`lg`, `16px`) para tarjetas de recetas e ingredientes; y esquinas sutiles o rectas (`sm`, `4px`) para placas fotográficas editoriales.

```yaml
rounded:
  none: 0px
  sm: 4px
  DEFAULT: 8px
  md: 12px
  lg: 16px
  xl: 24px
  full: 9999px
```

## Motion & Micro-interaction

El movimiento es ágil, preciso y discreto. Las respuestas táctiles en chips y botones ocurren en 100ms, mientras que las transiciones de paneles o resultados de API desaceleran suavemente en 240ms. No existen animaciones en bucle ni desplazamientos decorativos. Se respetan siempre las preferencias de `prefers-reduced-motion`.

```yaml
motion:
  state-change:
    duration: 100ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 240ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 160ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

- **Tono de voz**: Cercano, práctico y apetitoso, sin tecnicismos innecesarios. Habla en español natural, directo al grano ("¿Qué cocinamos hoy con tu nevera?").
- **Mayúsculas**: Tipo oración (*sentence case*) en encabezados, botones y etiquetas; mayúsculas sostenidas únicamente en micro-etiquetas técnicas como nombres de APIs o categorías de despensa.
- **Etiquetas de acción**: Siempre verbos orientados al resultado (`Buscar recetas`, `Escanear nevera`, `Añadir a despensa`, `Ver preparación`), nunca genéricos como `Enviar` u `OK`.
- **Datos y unidades**: Tiempos en minutos (`25 min`), porcentajes de coincidencia claros (`92% en casa`), cantidades en gramos o unidades cotidianas (`2 piezas`, `200 g`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Chip** → `@components/chip.html` — `chip-action`, `chip-input`, `chip-with-icon`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
