---
name: foto-producto
description: Fotos de producto con IA para vender (e-commerce, Instagram, catálogo) usando ComfyUI local.
---
# Foto de producto con Z-Image

1. Si no sabes qué producto es o para qué red, pregunta solo eso (una pregunta).
2. Escribe el prompt en INGLÉS con esta estructura, en una sola frase larga:
   `[producto con material, color y detalles] on [superficie], [fondo], [luz], [cámara], commercial product photography, sharp focus, high detail`
   - Superficie y fondo: mármol blanco, madera clara, fondo liso en color pastel, o escena de uso real.
   - Luz: "soft diffused studio lighting", "golden hour window light" o "hard light with crisp shadows".
   - Cámara: "shot on 85mm, f/4" para producto; "top-down flat lay" para varios objetos.
3. Tamaño según destino:
   - Instagram feed: ancho 1088, alto 1360 (4:5)
   - Historias / Reels / TikTok: 768 × 1344 (9:16)
   - Catálogo / web: 1024 × 1024
4. Llama a `generar_imagen` con ese prompt y tamaño. Corre en segundo plano y la imagen llega sola al Telegram del usuario.
5. Responde en una frase que ya la estás generando. Si después pide la ruta, `resultado_imagen` (sin id = la última) y ofrece abrirla con `abrir`.

Evita: texto o logos dentro de la imagen (Z-Image los deforma), manos sosteniendo el producto, más de un producto si no lo pidieron.
