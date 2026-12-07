# 🔌 Guía de Conexión de TPVs a Simbionte

Bienvenido a **Simbionte**. Conectar tu sistema de caja (TPV) o pasarela de pagos es el primer paso para activar nuestro **Motor Prescriptivo** y el **Escudo Anti-HERMES**. Una vez conectado, nuestra Inteligencia Artificial podrá analizar tus tickets en tiempo real, cruzar datos con tus cuentas bancarias y proteger tu rentabilidad.

> [!CAUTION]
> **Seguridad de Grado Bancario:** En Simbionte nos tomamos tu privacidad muy en serio. Todas tus credenciales, claves API y tokens se cifran con el estándar militar **AES-256** antes de guardarse en nuestra base de datos. Nadie del equipo de Simbionte tiene acceso a tus claves en texto plano.

A continuación, selecciona tu sistema y sigue los pasos para obtener los datos de conexión.

---

## 🏪 Ágora TPV
Ágora es un sistema líder en hostelería. Su conexión permite extraer el desglose detallado de IVA y productos por cada línea de ticket.

**Pasos para obtener tus credenciales:**
1. Inicia sesión en el panel de administración de tu servidor Ágora (o My Ágora en la nube).
2. Dirígete a la sección de **Configuración > Integraciones** o **API REST**.
3. Activa la API y genera una **API Key** (Clave de API).
4. Copia el **ID de Terminal** o código de tu local.
5. En Simbionte, pega tu API Key y tu ID de Terminal en los campos correspondientes.

🔗 **Documentación oficial para clientes:** [Soporte de Ágora POS](https://www.agorapos.com/soporte/)

---

## 💳 Redsys (Pasarela de Pagos)
Redsys es la red interbancaria española. Su conexión asegura la conciliación bancaria de los pagos con tarjeta.

**Pasos para obtener tus credenciales:**
1. Inicia sesión en el portal de administración de pagos de tu banco (Canales Redsys).
2. Ve a la sección **Comercios > Consulta de Datos**.
3. Allí encontrarás tu **FUC (Código de Comercio)** y el **Número de Terminal** (normalmente es `001`). *Este será tu ID de Comercio en Simbionte.*
4. Luego, ve a la sección de **Ver Clave Secreta (SHA-256)** y copia la clave. *Esta será tu API Key en Simbionte.*

🔗 **Documentación oficial para clientes:** [Portal de Integración Redsys](https://pagosonline.redsys.es/)

---

## ◼ Square
Square es un ecosistema global que nos permite extraer tanto tickets de venta como gestión de catálogo e inventario.

**Pasos para obtener tus credenciales:**
1. Inicia sesión con tu cuenta de Square en el [Panel de Desarrolladores de Square](https://developer.squareup.com/apps).
2. Haz clic en el signo **+** para crear una nueva aplicación y ponle de nombre "Simbionte".
3. Dentro de la aplicación, ve a la pestaña **Credentials** y copia el **Production Access Token** (Token de Acceso OAuth2).
4. Luego, ve a la pestaña **Locations** en el menú izquierdo y copia el **Location ID** (ID de tu restaurante). *Este será tu ID de Comercio en Simbionte.*

🔗 **Documentación oficial para clientes:** [Square Developer Support](https://developer.squareup.com/docs)

---

## ⚡ Lightspeed
Lightspeed (K-Series o L-Series) es ideal para operaciones multi-local, con APIs potentes en la nube.

**Pasos para obtener tus credenciales:**
1. Inicia sesión en tu **Lightspeed Back Office**.
2. Dirígete al menú de **Settings (Configuración) > Integration (Integraciones)** o **API**.
3. Selecciona la opción para crear un **Personal Access Token** o Clave API.
4. Asígnale permisos de lectura (Ventas, Menú) y copia la clave generada.
5. Pega esta clave en el campo correspondiente en Simbionte. El ID de comercio será el identificador de tu local en Lightspeed.

🔗 **Documentación oficial para clientes:** [Centro de Ayuda Lightspeed](https://developers.lightspeedhq.com/)

---

## ☁️ Poster POS
Poster es un potente sistema en la nube. Su integración permite la sincronización total del catálogo, recetas y mermas.

**Pasos para obtener tus credenciales:**
1. Inicia sesión en tu Consola de Administración de Poster (ej. `https://tu-restaurante.joinposter.com`).
2. En el menú de la izquierda, dirígete a **Configuración > Integraciones > Personal Access Tokens** (Tokens de Acceso Personal).
3. Haz clic en "Crear", asígnale el nombre "Simbionte" y activa los permisos de lectura de ventas y menú.
4. Copia el token alfanumérico largo. *Este será tu Access Token en Simbionte.*
5. **ID de Comercio:** En Simbionte, donde dice "ID de Comercio / Terminal", simplemente escribe el subdominio de tu restaurante (la primera parte de tu enlace de Poster. Ej: si tu link es `mi-local.joinposter.com`, escribe `mi-local`).

🔗 **Documentación oficial para clientes:** [Poster Developer & Support](https://dev.joinposter.com/)

---

> [!TIP]
> **¿Necesitas ayuda adicional?** 
> Si no encuentras los menús mencionados debido a actualizaciones en la interfaz de tu TPV, contacta al **Soporte Técnico de Simbionte** mediante el chat integrado y nuestro equipo te guiará en tiempo real.
