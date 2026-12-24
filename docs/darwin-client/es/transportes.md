# Transportes

Un transporte decide **dónde viven los tokens y quién puede leerlos**. Es la única decisión de
este cliente que es una decisión de seguridad y no una preferencia, y es obligatoria — no hay
default.

| | `BearerTransport` | `CookieTransport` |
| :-- | :-- | :-- |
| Dónde vive el token | El `TokenStorage` que le pases (memoria por defecto) | `HttpOnly`, en el navegador |
| Quién puede leerlo | Tu JS | Nadie del lado del cliente — ni este paquete |
| Uso típico | Apps nativas, SSR, cualquier cosa que no sea un navegador con el backend en el mismo sitio | SPA servida por (o con CORS+credentials hacia) el mismo backend Darwin |

## `BearerTransport`

```ts
import { BearerTransport, memoryStorage, localStorageAdapter } from "@hexcore-js/darwin-client";

// Por defecto: sólo en memoria del proceso — se pierde al recargar la página.
new BearerTransport({ storage: memoryStorage() });

// Persistido entre recargas.
new BearerTransport({ storage: localStorageAdapter() });
```

⚠️ **`localStorageAdapter()` no es una mejora gratis sobre `memoryStorage()`.** Un XSS que
exfiltra `localStorage` se lleva un token de *refresh* que vale semanas, no un access de dos
minutos. En un navegador, eso es precisamente para lo que existe `CookieTransport`. Persistir en
`localStorage` es un canje razonable en un entorno donde el XSS no está en el modelo de
amenazas, y uno malo en una web pública.

`memoryStorage()` es el default porque perder la sesión al recargar es una falla visible e
inofensiva, y la alternativa falla de forma invisible y cara.

### React Native y otros storages asíncronos

```ts
import { BearerTransport, fromAsyncStorage } from "@hexcore-js/darwin-client";

new BearerTransport({ storage: fromAsyncStorage(AsyncStorage) });
```

`fromAsyncStorage` adapta cualquier cosa con la forma `getItem`/`setItem`/`removeItem` que
devuelve promesas, que es lo que exponen el `AsyncStorage` de React Native y casi todos los
wrappers de almacenamiento seguro.

## `CookieTransport`

```ts
import { createDarwinClient, CookieTransport } from "@hexcore-js/darwin-client";

// En un navegador de verdad: lee la cookie CSRF de `document.cookie` sola.
const client = createDarwinClient({
  baseUrl: "https://api.ejemplo.com",
  transport: new CookieTransport(),
});
```

El refresh token lo setea el servidor como `HttpOnly`, así que este paquete nunca lo ve. Lo que
el transporte **sí** maneja es la otra mitad del contrato: Darwin usa **CSRF double-submit
derivado por HMAC**, o sea que todo request que muta estado tiene que devolver un valor que el
servidor puso en una cookie legible. `CookieTransport` lo lee y lo devuelve por vos.

`CookieTransport` exige `credentials: "include"` en cada request — el cliente ya se lo agrega
por su cuenta, no hay que configurarlo.

### Cookie jars

En un navegador el transporte lee `document.cookie` sin ninguna configuración. Fuera de uno —
SSR, tests, un runtime con la Cookie Store API — se le pasa un jar explícito:

```ts
import { CookieTransport, memoryCookieJar, cookieStoreJar } from "@hexcore-js/darwin-client";

new CookieTransport({ cookieJar: memoryCookieJar(cookieHeaderEntrante) }); // SSR / tests
new CookieTransport({ cookieJar: cookieStoreJar() });                      // Cookie Store API
```

| Jar | Lee de |
| :-- | :-- |
| `documentCookieJar()` | `document.cookie` — el default cuando existe `document` |
| `memoryCookieJar(header)` | Un string de header `Cookie:` que vos le pasás |
| `cookieStoreJar()` | La Cookie Store API asincrónica |

⚠️ **Construir un `CookieTransport` fuera de un navegador sin `cookieJar` tira.** Es
deliberado, y el error dice qué hacer: el jar existe para SSR (reenviar la cookie del request
entrante) y para tests, **no como modo de producción**. Fuera del navegador la recomendación es
`BearerTransport`.

### `csrfCookieName`

```ts
new CookieTransport({ csrfCookieName: "mi_csrf" });
```

Por defecto `"csrf"`, que es el default de `CookieConfig.csrf_name` del lado del servidor. Es el
nombre **base**, sin el prefijo `__Host-`: el transporte busca `__Host-<nombre>` y cae a
`<nombre>`, que son exactamente los dos valores que `CookieConfig.name_for("csrf")` puede
devolver según `secure`.

Ese fallback es el punto. El servidor emite `__Host-csrf` sobre HTTPS y `csrf` pelado sobre
HTTP, así que un único nombre hardcodeado acierta en producción y falla en desarrollo, o al
revés — y falla **en silencio**: sin la cookie el cliente no manda el header, y todo request que
muta estado vuelve como un 403 `CsrfValidationError` mientras los `GET` siguen andando. El
chequeo double-submit sólo cubre los métodos que mutan, así que el síntoma es "las lecturas van,
todas las escrituras fallan", que se lee como un bug de permisos y no lo es.

Pasar un nombre ya prefijado también funciona, y entonces se usa exactamente ese y nada más.
⚠️ Igual hay que cambiarlo si el despliegue configuró un `CookieConfig.csrf_name` propio.

### La API en otro origen (`app.ejemplo.com` → `api.ejemplo.com`)

La cookie de CSRF pertenece al host de la API, así que `document.cookie` de la página **no la
ve**: el jar vuelve vacío, no se manda el header, y toda escritura responde 403
`CsrfValidationError` mientras las lecturas siguen andando. El transporte lo cubre sin configurar
nada:

- guarda el token de la **cabecera de respuesta `X-CSRF-Token`** que el servidor manda con todo lo
  que emite la cookie (`signIn`, `refresh`, impersonación…) y lo devuelve en las escrituras. La
  cabecera sólo es legible si el CORS del servidor la expone — `create_app` lo hace con
  `AppFeatures(csrf=True)`;
- cuando una escritura se rechaza con 403 `CsrfValidationError` —la página se recargó y el token
  ya no está en memoria, o la sesión rotó— el cliente pide el vigente a `GET /auth/csrf` y
  **reintenta la escritura una vez**. Reintentar es seguro: el chequeo de CSRF rechaza antes de que
  corra el handler. Si el token que vuelve es el que ya se mandó, no reintenta: la causa es otra y
  se lanza el error original;
- **nunca toca `localStorage`.** El token es de la sesión; vive en una variable del transporte,
  `clear()` (sign-out) lo olvida, y una recarga lo recupera con `GET /auth/csrf`.

### CSRF y rotación de la sesión

El token CSRF es `HMAC(session_id)`, y el `session_id` no cambia al refrescar. Contra un servidor
anterior a eso cambia en cada refresh, y el cliente maneja los dos casos sin configurar nada:

- **Tras un refresh, la petición reintentada se vuelve a firmar con el token vigente.** Un 401
  refrescable hace refresh y reenvía; el reenvío lee otra vez el token del transporte, que el
  refresh acaba de actualizar con la cabecera `X-CSRF-Token` de su respuesta. Nunca se reenvía la
  firma vieja.
- **Un 403 `CsrfValidationError` dispara una sola recuperación** (`GET /auth/csrf`) y un solo
  reintento. Cubre la petición que salió firmada justo antes de que otra pestaña refrescara. Si el
  reintento también se rechaza, se lanza el error: no hay un tercer intento.
- **Una ráfaga concurrente con el access vencido hace un solo refresh.** Las demás peticiones
  esperan ese mismo refresh y se reenvían con el token nuevo (el servidor revoca la familia si ve
  dos refresh con el mismo token, así que esto no es opcional).

El 403 trae el `code` del servidor en `error.payload.code`: `CsrfTokenFromPreviousSession` (el
token era de una sesión anterior de la familia) o `CsrfTokenInvalid`. El cliente no decide con él:
recupera ante cualquier `CsrfValidationError`, y el token vigente que vuelve de `GET /auth/csrf`
distingue si valía la pena reintentar. Está ahí para que tu app lo registre.

Para desactivar la recuperación del 403 y ver el rechazo tal cual:

```ts
createDarwinClient({ baseUrl, transport, csrfRecovery: false });
```

Por defecto es `true`. No afecta al reenvío tras un refresh por 401, que **siempre** se vuelve a
firmar. Del lado del servidor, ver *CSRF y rotación* en la guía de Darwin.

Cuando la cookie **sí** es legible (mismo origen) manda el jar sobre el token en memoria, porque
es el valor que el servidor compara.

#### `crossOrigin: true`

```ts
new CookieTransport({ crossOrigin: true });
```

Declara que la API está en otro host, así que la cookie nunca se puede leer. El transporte entonces:

- **no mira ninguna cookie**: no hace falta `cookieJar` y se puede construir fuera de un
  navegador;
- trabaja sólo con el token **en memoria** (de la cabecera `X-CSRF-Token` o de `GET /auth/csrf`);
- **pide el token antes de la primera escritura** cuando la página se recargó y no lo tiene, en
  vez de provocar un 403 para recuperarse después. Un solo `GET /auth/csrf` aunque varias
  escrituras arranquen a la vez; las lecturas nunca lo piden. Sin sesión (401) la escritura sale
  sin token y el cliente no vuelve a preguntar hasta que haya un sign-in.

`csrfRecovery` queda como red de seguridad para el resto (sesión rotada por otra pestaña, por
ejemplo). El servidor necesita `IdentityConfig.expose_csrf_header` activo (el default) para que las
cabeceras del sign-in y del refresh lleguen a la página.

⚠️ **Un transporte de cookie en un despliegue cross-site también necesita el servidor
configurado en consecuencia.** `SameSite`, `Secure` y el header CORS
`Access-Control-Allow-Credentials` se setean del lado de Darwin; equivocarse aparece como una
sesión que nunca autentica en silencio, no como un error. Ver la
[guía de configuración de Darwin](../../hexcore/es/configuracion.md#seguridad-cors).

## Cuál elegir

Usá `CookieTransport` cuando el frontend es una app de navegador y el backend es Darwin en el
mismo sitio (o en un sitio que controlás, con CORS y credentials). Es la única opción donde un
XSS exitoso no puede robarse un refresh token de larga vida.

Usá `BearerTransport` en todo lo demás: apps nativas, CLIs, servidor a servidor, y SSR, donde no
hay `document.cookie` del que hacer double-submit ni modelo de origen del navegador en el que
apoyarse.

Si estás haciendo SSR para una app de navegador, probablemente uses los dos — `memoryCookieJar()`
con el header `Cookie` del request entrante en el servidor, y el jar de `document.cookie` por
defecto una vez hidratado. Ver [Sesión y store → SSR](./sesion-y-store.md#ssr).

---

Sigue: **[Sesión y store](./sesion-y-store.md)**.
