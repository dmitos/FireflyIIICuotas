# Firefly Cuotas (web)

Aplicación web, en Docker, para cargar **compras en cuotas** con tarjeta de crédito en [Firefly III](https://www.firefly-iii.org/). Ingresás la compra una vez y se crea una transacción por cuota, con la fecha y el monto que corresponden según el cierre de la tarjeta.

Cada persona la instala con su propia instancia de Firefly III y su propio token de acceso personal.

## Instalación

```bash
git clone <este repositorio>
cd FireflyCuotas
cp .env.example .env      # ajustá lo que necesites
docker compose up -d --build
```

Abrí `http://127.0.0.1:8011`. La primera vez aparece un asistente: creás el usuario administrador y, opcionalmente, vinculás tu Firefly III (URL + token). El token se guarda **cifrado** en el volumen de datos.

Token: Firefly III → Opciones → Perfil → OAuth → *Personal Access Tokens*.

Si tu Firefly III corre en Docker en el mismo equipo, `FIREFLY_NETWORK` (en `.env`) debe ser el nombre de su red, y la URL es `http://<contenedor>:<puerto interno>` (por ejemplo `http://firefly_iii_core:8080`). Si está en otra máquina, usá su URL normal.

## Cálculo de cuotas

Cada cuota se fecha el **día de pago** del mes en que pagás el resumen que la incluye, para que los reportes de Firefly muestren el gasto en el mes en que sale la plata. La fecha real de la compra queda en el campo *book date*.

- Compra **antes** del día de cierre → entra en el resumen de ese mes. Compra **desde** el día de cierre → entra en el resumen del mes siguiente.
- El resumen se paga el **primer día de pago posterior a su cierre**: si el día de pago es mayor que el de cierre (cierre 5, pago 6) se paga el mismo mes; si es igual o menor (cierre 26, pago 10) se paga el mes siguiente.
- Cada cuota siguiente se paga un mes después de la anterior.
- Si el mes destino es más corto que el día pedido, se usa su último día.

Ejemplos (cierre 26, pago 10, 3 cuotas): compra 15/10/2026 → 10/11, 10/12, 10/01. Compra 30/10/2026 → 10/12, 10/01, 10/02.
Con cierre 5 y pago 6, 2 cuotas: compra 07/10/2026 → 06/11, 06/12.

**Cierre que se corre:** el cálculo usa el día de cierre guardado de la tarjeta. Si un mes el cierre real fue otro, debajo del preview se muestra a qué resumen entra la compra («cierra el 03/10 y la primera cuota se paga el 10/10») y podés cambiar la fecha de cierre de ese resumen; las cuotas se recalculan a partir de ella (acepta desde la fecha de la compra hasta 62 días después). Es solo para esa compra: no cambia el día de cierre guardado.

**Montos:** admiten los decimales de la moneda de la tarjeta (los toma de Firefly). El total se divide en partes iguales de la unidad mínima y el resto se suma a la última cuota, así la suma siempre coincide con el total.

El código está en `app/cuotas.py` (sin dependencias de web ni de la API) y tiene tests.

## Editar antes de cargar

La tabla de cuotas es editable: podés cambiar **fecha, monto y descripción** de cada una. Debajo se muestra la suma y si difiere del total. «Revisar y cargar» abre un resumen final antes de enviar nada a Firefly III.

Si una cuota falla, las demás quedan creadas y se puede **reintentar solo las que faltan**: cada carga lleva un identificador y no se duplican las ya enviadas.

## Seguridad

- Login con usuario y contraseña (argon2, mínimo 10 caracteres). Solo el administrador crea usuarios; no hay registro abierto.
- Bloqueo temporal tras 5 intentos fallidos por IP y por usuario.
- Sesiones en el servidor, cookie `HttpOnly` + `SameSite=Lax` + `Secure`; token CSRF en cada acción y verificación de `Origin`.
- Cabeceras CSP, `X-Frame-Options`, `nosniff`. Sin scripts ni estilos inline.
- El token de Firefly se cifra en reposo (Fernet). La clave se genera en el volumen o se define con `SECRET_KEY`.
- El contenedor corre sin root.

**Para exponerla a internet:** publicala detrás de un proxy inverso con **HTTPS** apuntando a `127.0.0.1:8011` (por defecto solo escucha en loopback). Que el proxy conserve el `Host` y envíe `X-Forwarded-For`. Con `COOKIE_SECURE=true` (por defecto) el login solo funciona por HTTPS o desde `localhost`; usá `COOKIE_SECURE=false` solo para probar por http.

Si cambiás `BIND_ADDR` a `0.0.0.0`, fijá `FORWARDED_ALLOW_IPS` a la IP de tu proxy.

## Desarrollo

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e '.[test]'
pytest
```

Datos y secretos viven en el volumen `fireflycuotas_data` (`/data`): hacé backup de ese volumen.
