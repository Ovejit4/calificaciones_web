# Bootstrap vendorizado

- Versión: **Bootstrap 5.3.9** (licencia MIT, ver `LICENSE`).
- Origen: `https://cdn.jsdelivr.net/npm/bootstrap@5.3.9/dist/` (`css/bootstrap.min.css`,
  `js/bootstrap.bundle.min.js` y sus `.map`).
- Verificación (05-12-2026): los cuatro archivos son idénticos byte a byte a los del paquete
  npm `bootstrap-5.3.9.tgz`, cuya integridad sha512 coincide con la publicada en
  `registry.npmjs.org` (`sha512-20cU0rcfw8WdxtVb…SKk/w==`).
  - `bootstrap.min.css` 232 360 bytes, sha256 `9caac977a0af0c2229abd397eee3345899c4020da2a1a0b711c1cc543fe3719d`
  - `bootstrap.bundle.min.js` 80 669 bytes, sha256 `4ad2ad30a7df1fa0a615c4cfeb1aeffbe92019a8dff0262c99464acbd56dca5c`

Se sirve desde `static` (sin CDN en tiempo de ejecución). Los colores y medidas del
informe se aplican en `portal/static/portal/tema.css`, que se carga después de
`bootstrap.min.css`. No editar estos archivos: para actualizar, reemplazarlos por los
de una versión nueva y actualizar este README.
