## hexcore-v11.9.1 (2027-01-01)

### Fix

- **darwin**: los permisos de un token de API valen con cualquier motor de autorización

## hexcore-v11.9.0 (2027-01-01)

### Feat

- **darwin**: plugin api_token para que otro sistema llame a la API sin ser un usuario

## hexcore-v11.8.0 (2026-12-24)

### Feat

- **ci**: allow manual release bump recovery

### Fix

- **ci**: route version bumps through GitHub App PRs
- **darwin**: document stable session state
- **darwin**: revocar durante una rotación no deja la sesión viva
- **darwin**: el session_id no cambia al refrescar el token

## hexcore-v11.7.0 (2026-11-18)

### Feat

- **domain**: versión de UUID configurable, global o por entidad y modelo

## hexcore-v11.6.0 (2026-11-13)

### Feat

- **darwin**: `expose_csrf_header` y modo `crossOrigin` del cliente para la API en otro host

## hexcore-v11.5.0 (2026-11-13)

### Feat

- **darwin**: los eventos de identidad llevan la IP y el navegador del cliente

## hexcore-v11.4.0 (2026-11-13)

### Feat

- **darwin-client**: csrfRecovery configurable y tests de la secuencia CSRF con rotación
- **darwin**: el 403 de CSRF distingue el token de una sesión anterior de uno inválido

## hexcore-v11.3.0 (2026-09-30)

### Feat

- **darwin-client**: token CSRF en memoria y un reintento ante el 403 de CSRF
- **darwin**: GET /auth/csrf y X-CSRF-Token en las respuestas que emiten la cookie
- **api**: cors_origin_predicate, cors_expose_headers y cors_max_age

### Fix

- **api**: el CORS de create_app envuelve a la auth y al CSRF

## hexcore-v11.2.0 (2026-09-26)

### Feat

- **darwin**: permitir un predicado de origen dinámico en trusted_origins

### Fix

- **packaging**: declarar sqlalchemy[asyncio] en sql/darwin-sqlalchemy/all

## hexcore-v11.1.0 (2026-09-23)

### Feat

- **darwin-client**: refresco de sesión en segundo plano, sin matar la sesión por un fallo transitorio

### Fix

- **darwin**: eliminar el round-trip redundante en la rotación de refresh

## hexcore-v11.0.3 (2026-09-23)

### Fix

- **darwin**: un kid desconocido o retirado daba 500 en vez de 401

## hexcore-v11.0.2 (2026-09-21)

### Fix

- **deprecations**: ejecutar en el código las remociones que 11.0 ya anunció

## hexcore-v11.0.1 (2026-09-21)

### Fix

- **darwin**: los startup steps de los plugins rompían el arranque

## hexcore-v11.0.0 (2026-09-18)

### Feat

- **darwin**: ronda de correcciones rbac/drbac para 10.4 (HC-8..HC-22)

## hexcore-v10.4.0 (2026-09-18)

### Feat

- **darwin**: ronda de correcciones rbac/drbac para 10.4 (HC-8..HC-22)

## hexcore-v10.3.0 (2026-09-18)

### Feat

- **darwin-client**: drbac — cliente TypeScript (Fase F6 de rbac/drbac)
- **darwin**: drbac — persistencia, PDP, PIP y router (Fase F5 de rbac/drbac)
- **darwin**: drbac — lenguaje de condiciones (Fase F4 de rbac/drbac)
- **darwin-client**: rbac — cliente TypeScript (Fase F3 de rbac/drbac)
- **darwin**: rbac — servicio, resolver, provider y router (Fase F2 de rbac/drbac)
- **darwin**: rbac — dominio y persistencia (Fase F1 de rbac/drbac)

### Fix

- **darwin**: drbac no confunde latencia de la base con budget de evaluacion
- **ci**: agregar darwin-rbac a la matriz de extras y a extra_smoke

## hexcore-v10.2.0 (2026-09-17)

### Feat

- **darwin**: contrato de autorización en el núcleo (Fase F0 de rbac/drbac)

### Fix

- **darwin-client**: regenerar error-codes.ts con AccessDeniedError
- **darwin**: regenerar el contrato de errores con AccessDeniedError

## hexcore-v10.1.0 (2026-09-17)

### Feat

- **darwin**: el estado de la cuenta lo aporta la app y viaja en el token

## hexcore-v10.0.0 (2026-09-17)

### BREAKING CHANGE

- `User.email` pasa de `str` a `str | None`, y el parámetro `email` de
`IdentityService.sign_in()` se llama ahora `identifier`. El nombre viejo sigue resolviendo
con un `DeprecationWarning` y se elimina en 11.0; el cuerpo HTTP de `/auth/sign-in` acepta
`identifier`, `email` y `username`, así que un front de 9.x no necesita cambios.

### Feat

- **darwin**: login por username, email opcional, y las sesiones dejan de perder los permisos

## hexcore-v9.7.4 (2026-09-16)

### Fix

- **test**: el warning se busca, no se asume que sea el primero capturado
- **deps**: sube SQLAlchemy a 2.0.54 para que Python 3.14 tenga greenlet
- **deps**: sube pydantic en el lock para que 3.14 tenga wheels
- **packaging**: el paquete no declaraba ningún classifier, y el badge de Python decía "missing"

## hexcore-v9.7.3 (2026-09-16)

### Fix

- **skill**: el frontmatter de SKILL.md no parseaba como YAML

## hexcore-v9.7.2 (2026-09-16)

### Fix

- **darwin-client**: los mensajes de error de runtime pasan a inglés
- **darwin-client**: el default de `csrfCookieName` no coincidía con ningún nombre que el servidor emita
- **ci**: el bump no falla cuando no hay nada que publicar

## hexcore-v9.7.1 (2026-09-16)

### Fix

- **ci**: publish-darwin-client-to-npm no falla si la versión ya está publicada

## hexcore-v9.7.0 (2026-09-16)

### Feat

- **darwin-client**: automatiza el versionado y la publicación a npm

## hexcore-v9.6.0 (2026-09-16)

### Feat

- **darwin-client**: subpaths de navegador — /webauthn y /store
- **darwin-client**: plugins de magicLink, oauth, passkey, impersonate y organization

## hexcore-v9.5.0 (2026-09-16)

### Feat

- **darwin-client**: sistema de plugins — definePlugin, registro explícito, twoFactor

## hexcore-v9.4.0 (2026-09-16)

### Feat

- **darwin-client**: núcleo vivo — fetcher, store de sesión, refresh single-flight

## hexcore-v9.3.0 (2026-09-15)

### Feat

- **darwin-client**: esqueleto del paquete + capa de transporte

### Fix

- **ci**: working-directory de node.yml a nivel de job, no de workflow

## hexcore-v9.2.1 (2026-09-15)

### Fix

- **ci**: pushear la rama y el tag por separado, no con --follow-tags

## hexcore-v9.2.0 (2026-09-15)

### Fix

- **ci**: bump_ver.yml regenera el contrato de Darwin en cada release

## hexcore-v9.1.0 (2026-09-15)

### Feat

- **darwin**: vuelca el contrato HTTP a packages/darwin-client/openapi/
- **darwin**: response_model en las rutas que devolvían Response o dict
- **darwin**: el challenge de 2FA viaja en el cuerpo del 401

## hexcore-v9.0.2 (2026-09-15)

### Fix

- **release**: version_provider a pep621 y push explícito en bump_ver.yml

## 9.0.1 (2026-09-11)

### Fix

- **uow**: SqlAlchemyUnitOfWork ya no pierde eventos con más de una escritura

## 9.0.0 (2026-09-11)

### BREAKING CHANGE

- SqlAlchemyUnitOfWork.commit() recolecta los eventos ANTES de
comitear. El orden anterior era un defecto silencioso: comiteaba primero y recien
despues llamaba a collect_domain_events(), que recorre session.new|dirty|deleted
-- y post-commit esas tres colecciones estan vacias. O sea que el UoW no recogia
ningun evento y no publicaba nada, sin error y sin log. Toda aplicacion que use
este UoW empieza a recibir eventos que antes no llegaban, asi que un handler
suscrito y nunca ejecutado ahora se ejecuta.
- collect_domain_entities() devuelve una lista, no un set.
BaseEntity es un modelo de pydantic mutable, asi que no define __hash__ y
set.add() levanta TypeError: unhashable type. Nunca salto porque el metodo no
llegaba a ejecutarse con nada adentro -- un defecto tapaba al otro. Se deduplica
por identidad y no por igualdad, porque dos entidades distintas con los mismos
campos son iguales para pydantic y drenarle los eventos a una sola perderia los
de la otra.
- hexcore.domain.events.EventBus queda como alias deprecado de
AbstractEventBus y se elimina en 10.0. Se aliasa al reemplazo porque los dos
ABCs eran estructuralmente identicos: lo unico que cambia es que un bus que
subclaseaba el viejo ahora si pasa el issubclass contra AbstractEventBus.
- hexcore.infrastructure.events.events_backends.memory.InMemoryEventBus
queda deprecado en favor del de hexcore.cqrs, que es un superconjunto estricto.
El paquete hexcore.infrastructure.events entero se elimina en 10.0.
- los buses de eventos despachan por MRO. Un handler suscrito a
una clase base ahora recibe sus subclases, donde antes no recibia nada. Los
handlers registrados en dos niveles corren una sola vez.
- DomainEvent.event_name usa removesuffix en vez de replace, que
quitaba todas las apariciones: EventLogCreatedEvent daba "LOGCREATED". Esto
cambia las routing keys de RabbitMQEventBus, y rabbitmq.py reimplementaba la
misma heuristica del lado del subscribe -- las dos cambian en este commit, o el
publisher rutearia con una clave y el binding del consumidor estaria armado con
la otra, y AMQP descarta lo que no matchea sin ningun error. Un despliegue con
mensajes en vuelo necesita bindear las dos claves durante una version.
- ServerConfig.event_bus usa default_factory. El default anterior
se evaluaba una vez al definir la clase, asi que todo ServerConfig del proceso
compartia el mismo bus y el mismo diccionario de handlers.
- RedisEventBus confirma el mensaje despues de que los handlers
terminan, no antes. El xack estaba dentro del try y se ejecutaba igual cuando un
handler fallaba, asi que el mensaje salia del PEL y se perdia. Ahora queda
pendiente y se puede reclamar con XAUTOCLAIM.

### Feat

- **eventsourcing**: configuracion declarativa, contenedor y fachada publica
- **eventsourcing**: adaptadores sobre MongoDB y sobre Redis Streams
- **eventsourcing**: el UoW persiste los eventos antes de comitear, y el relay
- **eventsourcing**: adaptador del event store sobre SQLAlchemy
- **cqrs**: un solo puerto de bus de eventos, y despacho por jerarquia
- **eventsourcing**: Projector con checkpoint, rebuild y ventana de seguridad
- **eventsourcing**: EventSourcedRepository
- **eventsourcing**: adaptadores en memoria del store, snapshots y checkpoints
- **eventsourcing**: AggregateRoot con replay, version y snapshots
- **eventsourcing**: los puertos del event store
- **cqrs**: handlers_for resuelve handlers por jerarquia de eventos

### Fix

- **testing**: FakeUnitOfWork lee los eventos donde BaseEntity los guarda
- **deprecation**: REMOVED_IN vuelve a apuntar a un major futuro

### Refactor

- **domain**: extrae EventRecorder de BaseEntity

## 8.0.0 (2026-08-27)

### BREAKING CHANGE

- `[darwin]` ya no trae sqlalchemy ni alembic. Un despliegue que
usaba identidad con SQL tiene que pasar a `hexcore[darwin,darwin-sqlalchemy]`.
Y los modulos de persistencia se movieron a `**/orms/sqlalchemy/` — afecta a
quien importaba los mixins para su paquete `models/`.
- los nombres anteriores a 5.0 ya no resuelven. Son renombres, no
cambios de comportamiento, así que la migración es mecánica: la tabla de reemplazos
está en el README, sección "Versiones y soporte". Para ver qué usás antes de subir,
corré tus tests con `-W "default::DeprecationWarning"` en 6.x.
- `import_all_models` propaga los `ImportError` de los módulos que
recorre, donde antes fallaba en silencio, y ahora devuelve `list[str]` en vez de
`None`. Un proyecto con un módulo roto bajo `models/` va a fallar al migrar en
vez de generar una migración incompleta.

### Feat

- **darwin**: un extra por plugin, y el nucleo deja de nombrarlos
- **darwin**: backend de Beanie para los cuatro plugins con almacenamiento
- **darwin**: backend de almacenamiento en Beanie/MongoDB
- **darwin**: kit de testing y deprecacion de hexcore.domain.auth
- **darwin**: organization, y el ultimo owner que ahora si es atomico
- **darwin**: passkey, con la deteccion de clonado que casi nadie hace
- **darwin**: impersonate, con techo real y sin cadenas
- **darwin**: oauth con PKCE, y la vinculacion que no se hace sola
- **darwin**: two_factor, y el punto de extensión del sign-in
- **darwin**: sistema de plugins, magic_link y la sub-app de CLI
- **darwin**: borde HTTP — transportes, CSRF, router y dependencias
- **darwin**: el actor cruza la cola en un sobre firmado
- **darwin**: capa de aplicación, contenedor y flujos de sesión
- elimina la superficie de API anterior a 5.0
- **darwin**: marca Darwin como API provisional
- **darwin**: capa de crypto — hashing, claves, tokens y revocación
- **darwin**: capa de persistencia del módulo de identidad
- **darwin**: capa de dominio del módulo de identidad
- **typing**: stubs generados para las 3 fachadas perezosas
- **sql**: convención de nombres de constraints

### Fix

- **ci**: publicar deja de ser un paso sin verificar
- **ci**: el job de imports pelados medía lo que no debía
- **darwin**: plugins= acepta una lista, y si no, el error lo explica
- **darwin**: ningun plugin fuerza un backend de almacenamiento
- **darwin**: el esquema llega a Alembic y a init_beanie, plugins incluidos
- **sql**: --autogenerate ya no dropea las tablas del framework

### Refactor

- **typing**: 59 a 39, y cinco defectos reales que estaban tapados
- **typing**: ningun # type: ignore pelado, y la regla que lo sostiene
- **typing**: el respaldo de un extra ausente no le gana al checker
- **typing**: los adaptadores de cola no degradan sus firmas a Any
- **typing**: los repositorios genericos dejan de resolver a una clase vacia
- **darwin**: separa el nucleo del almacenamiento en tres extras

## 7.0.0 (2026-08-27)

### BREAKING CHANGE

- `allow_credentials` pasa a `False` si `allow_origins` contiene
`"*"`. Para sesiones por cookie declará tus orígenes:
`allow_origins=["http://localhost:3000"], allow_credentials=True`.
- los paquetes top-level `tests`, `scripts`, `refs` y `dist`
dejan de instalarse con `hexcore`. Si algo hacía `import scripts` esperando los
del repo, dejará de resolver.
- `client_ip_key` ignora `X-Forwarded-For`. Detrás de un
balanceador, pasá a `forwarded_ip_key(trusted_proxies=[...])` o vas a limitar a
todos los clientes juntos.
- con `debug=False` y sin `allow_origins` explícito, el default
deja de ser `["*"]`. Si servías una API pública sin cookies, poné
`allow_credentials=False`; si tenés un frontend, declará sus orígenes.

### Feat

- **api**: headers_for en los exception handlers

### Fix

- **ci**: el workflow de tipado no parseaba y fallaba entero en 0 s
- **config**: el invariante de CORS vale siempre, no sólo fuera de debug
- **api**: el rate limit de login era esquivable
- **config**: allow_origins ya no queda en ["*"] con credenciales


- la wheel deja de publicar tests, scripts, refs y dist

## 6.2.1 (2026-08-04)

### Fix

- declara 6.x como serie activa en la política de soporte

## 6.2.0 (2026-07-30)

### Feat

- exporta ResponseFactory desde la fachada hexcore.fastapi
- las rutas de health se adoptan por partes

### Fix

- declara 6.x como serie activa en la política de soporte
- declara 6.x como serie activa en la política de soporte
- install_request_id_logging avisa en vez de ser un no-op silencioso

## 6.1.0 (2026-07-30)

### Feat

- CronJobDefinition lleva description, y el seed la persiste
- build_root_router acepta una secuencia de hijos, no sólo un mapa

### Fix

- declara 6.x como serie activa en la política de soporte
- declara 6.x como serie activa en la política de soporte

## 6.0.2 (2026-07-30)

### Fix

- declara 6.x como serie activa en la política de soporte
- mueve REMOVED_IN a 7.0 y lo blinda con un test

## 6.0.1 (2026-07-30)

### Fix

- declara 6.x como serie activa en la política de soporte

## 6.0.0 (2026-07-30)

### Feat

- emite DeprecationWarning en toda la superficie de API anterior a 5.0

## 5.0.0 (2026-07-29)

### Feat

- fachadas hexcore.cqrs, hexcore.sql y hexcore.fastapi

### Fix

- **task_queues**: un event loop persistente por proceso worker de Celery

### Refactor

- borra MiddlewareConfig y las constantes muertas de la CLI

## 4.0.0 (2026-07-29)

### Feat

- **testing**: publica hexcore.testing con dobles, helpers y fixtures
- **api,dtos**: paginación por cursor y mejoras a build_query_endpoint
- **api**: create_app() con cero configuración en el camino feliz
- **api**: build_lifespan composable con teardown garantizado en orden inverso
- **api**: health checks que sondean las dependencias de verdad
- **api**: utilidades de SSE, heartbeat de WebSocket y límite de conexiones
- **api**: rate limiting como dependencia sobre el puerto ICache
- **api**: providers FastAPI del CQRS con una sola fuente de verdad
- **api**: register_exception_handlers para mapear excepciones de dominio a HTTP
- **workers**: run_cqrs_worker con muerte mutua y drenaje ordenado
- **cqrs**: tabla, repositorio y seed de cron_jobs de serie
- **api**: middlewares de request-id/timing y composición declarativa de routers

### Fix

- **cqrs**: no descartes un enqueuer presente pero falsy

## 3.0.0 (2026-07-29)

### Feat

- **uow**: session_scope y uow_scope para código fuera de FastAPI
- **sql**: capa de sesión configurable, con expire_on_commit=False y DSN normalizado
- **cqrs**: event_bus y serializer opcionales en CQRSConsumer
- **task_queues**: register_hexcore_*_tasks idempotente
- **cqrs**: HandlerRegistry thread-safe de verdad y marcador explícito de factory
- **cqrs**: on_error configurable en los lock providers y logs distinguibles
- **cqrs**: catch-up real en DynamicScheduler y deduplicación por ocurrencia
- **cqrs**: CQRSFactory propaga enqueuer y serializer a los buses in-memory

### Fix

- **task_queues**: enqueue_event lanza NotImplementedError en vez de perder el evento
- **cqrs**: TransactionMiddleware fuera del default y con uow_factory obligatorio
- **cqrs**: PostgresLockProvider purga las filas de lock expiradas
- **cqrs**: el worker ejecuta los background commands en vez de reencolarlos
- **cqrs**: resuelve los __qualname__ anidados en serializer y consumer

## 2.5.0 (2026-07-28)

### Feat

- refactor repositories and make heavy dependencies optional

### Fix

- install anyio in pytest workflow to support async tests
- add anyio to dev dependencies to fix pytest async execution in CI
- make dummy classes generic and skip tests when optional dependencies are missing

## 2.4.0 (2026-07-27)

### Feat

- Add Redis and PostgreSQL Event Buses for real-time Pub/Sub
- Task queues adapters (Celery, Procrastinate) for smart routing

## 2.3.0 (2026-07-27)

### Feat

- smart routing decorators and utilities for background tasks

## 2.2.0 (2026-07-27)

### Fix

- **test**: mock aio_pika to prevent ModuleNotFoundError in CI

### Refactor

- make sqlalchemy engine initialization fully lazy for workers

## 2.1.0 (2026-07-27)

### Feat

- add core CQRS abstractions, pipelines, and factory

### Refactor

- migrate IEventDispatcher to EventBus and ensure backward compatibility

## 2.0.6 (2026-06-25)

### Fix

- **cli**: error de typer provocaba bloqueo completo de la api

## 2.0.5 (2026-05-19)

### Fix

- **utils.py**: valor de un campo serializado se eliminaba al momento de aplciars elos serializadores cuando la Key A era igual que la Key B
- **UseCase**: solo para hacer un bump version

## 2.0.4 (2026-05-02)

### Refactor

- **UseCase**: delete bound for accept any return type

## 2.0.3 (2026-04-08)

### Fix

- **aplication**: fix final de tipados

## 2.0.2 (2026-04-08)

### Fix

- **aplication**: firma erronea en el use case base

## 2.0.1 (2026-04-08)

### Fix

- **query**: harden query validation and sorting behavior

## 2.0.0 (2026-04-08)

### Breaking

- release major 2.0.0 after versioning reset and tag cleanup

### Feat

- **feat:add-project-templates-for-init-command-and-folder-agnostic**: hexcore

### Fix

- **query**: harden query validation and sorting behavior

## 1.7.0 (2026-04-08)

### Feat

- **repositories**: add repository module normalization and priority handling

## 1.6.8 (2026-03-30)

### Fix

- **repositories**: ignore alias duplicates during repository discovery

### Refactor

- **uow**: better repositories discover

## 1.6.7 (2026-03-30)

### Fix

- **repositories**: harden repository discovery and uow injection

## 1.6.6 (2026-03-28)

### Fix

- **infrastructure.repositories**: finally fix of row mapping objects

## 1.6.5 (2026-03-28)

### Fix

- **infrastructure.repositories**: best robust for row-like sqlalchemy objects in to_entity_from_model_or_document util

## 1.6.4 (2026-03-28)

### Fix

- **repositories**: support Row mapping in to_entity utility and add tests

## 1.6.3 (2026-03-28)

### Fix

- **uow**: avoid duplicate rollback in async session lifecycle

## 1.6.2 (2026-03-28)

### Fix

- **domain.uow,-infrastructure.uow**: corregir manejo de rollback en caso de error y optimizar cierre de sesión

## 1.6.1 (2026-03-28)

### Fix

- **infrastructure.repositories.orms.sqalchemy.session**: fallo al cerrar la conexion mientras se realizaba una transaccion

## 1.6.0 (2026-03-28)

### Feat

- **domain.reposotiries,-infrastructure.repositories.implementations-and-orms-utils**: implement limit/offset pagination in repository methods

## 1.5.1 (2026-03-27)

### Fix

- **infrastructure.uow**: set the inject repositories in the init def

## 1.5.0 (2026-03-27)

### Feat

- **infrastructure.uow**: add the auto repo register in the uow

## 1.4.2 (2026-03-26)

### Fix

- **config.py**: only build new version

## 1.4.1 (2026-03-26)

### Fix

- **README.md**: readme.md

## 1.4.0 (2026-03-26)

### Fix

- **hexcore.domain.uow.IUnitOfWork**: delete iunitofwork function

## v1.3.2 (2025-10-05)

## v1.3.1b (2025-10-05)

## v1.3.1a (2025-10-05)

## 1.3.1 (2025-09-15)

### Fix

- **cli.py**: fix files schemes

## 1.3.0 (2025-09-15)

### Fix

- **pyproject.toml**: add ruff obligatory module

## 1.2.0 (2025-09-15)

### Feat

- **cli.py**: new argument in init_project

## 1.1.0 (2025-09-15)

### Fix

- **stubs**: fix stubs files maker

### Refactor

- rename ORM/ODM repo implements
- delete Permissions Enum and SQLTenant

## 1.0.2 (2025-09-15)

### Fix

- fix returns types

## 1.0.1 (2025-09-14)

### Fix

- add pyi files fixer, fix bug config loader, add new cli fow execute the scripts
