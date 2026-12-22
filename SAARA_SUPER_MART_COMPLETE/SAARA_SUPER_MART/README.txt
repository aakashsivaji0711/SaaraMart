SAARA SUPER MART — LOCAL SETUP

Requirements
- Windows 10/11
- Python 3.9 or newer
- Internet access for the remote product photography and Google Fonts

Run in VS Code
1. Open the SAARA_SUPER_MART folder in VS Code.
2. Open Terminal > New Terminal and select PowerShell.
3. Run these commands from the project folder:

   py -3 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   $env:ADMIN_USERNAME = "owner"
   $env:ADMIN_PASSWORD = "set-a-unique-password-of-at-least-12-characters"
   $env:SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
   $env:GOOGLE_CLIENT_ID = "your-google-oauth-client-id"
   $env:GOOGLE_CLIENT_SECRET = "your-google-oauth-client-secret"
   python -m flask --app app init-db
   python app.py

4. Open http://127.0.0.1:5000
5. To sign into the private admin panel, open
   http://127.0.0.1:5000/saara-owner-panel and use the username/password you set
   above. The admin URL is intentionally not linked from the public storefront.

Keep the VS Code terminal open while using the website. `python app.py` runs the
Flask backend in that terminal; closing the terminal or pressing Ctrl+C stops
the server and causes browser requests to fail with connection refused. If the
server has stopped, activate `.venv` again and rerun `python app.py`.

The admin password and secret key above are set for the current PowerShell
terminal only. Keep the same SECRET_KEY when restarting the app to preserve
sessions. Set fresh, private values before deployment. Never use Flask debug
mode or expose the development server directly to the internet.

Features
- Product catalogue, category/search filters, wishlist, session basket and
  WhatsApp basket sharing.
- Product variants with separate size/unit, price, discount, stock and enabled
  state. Supported units are kg, g, L, ml, pcs, packet, box and dozen. Cart and
  order lines store the exact selected variant and price.
- Customer registration with a unique mobile number, optional email, hashed
  passwords, sign-in, profile editing, saved addresses and password changes.
  Google sign-in remains optional and does not replace customer passwords.
- Checkout requires a signed-in customer. Order history, detail, tracking,
  cancellation and customer invoices are authenticated and scoped to the
  current customer on the server. Admin order views remain separate.
- Password reset uses a signed, single-use, time-limited link sent by SMTP. Set
  the SMTP environment variables below to enable delivery. Without SMTP, the
  reset form does not claim that a link was sent; customers should contact the
  store.
- Product discounts, variant-level stock checks, delivery fees and WhatsApp
  order support.
- Cash on Delivery and UPI intent support. UPI is always shown as awaiting
  manual confirmation; the app does not claim a payment succeeded without
  verification. A real online payment integration requires a provider and
  server-side signature/webhook verification.
- Google Pay / UPI intents use the supplied payee ID `8675743929@ibl` by
  default. Override it with `SHOP_UPI_ID` if the store's UPI ID changes.
- Hidden admin login with password hashing and CSRF checks, product and variant
  create/edit/delete, image uploads, editable categories, searchable order
  management, status updates, printable invoices and CSV export.
- Shopping animations include reveal effects, variant price updates, cart
  motion, order progress and reduced-motion accessibility. A promotional
  countdown appears only when its offer and timezone-aware expiry are set.
- The homepage hero uses the image URL provided for this project; starter
  product images use Unsplash-hosted image URLs. Uploaded admin images are stored
  in static/uploads. Replace remote images with licensed store photography for
  production.

Database
- SQLite database: saara.db (created in the project folder).
- Existing database tables are upgraded additively when the app starts.
  Existing products receive one initial variant preserving their stored price,
  unit and stock; admins can add further variants in the product manager.
  Older Google customer records are copied into the current customer account
  table, and existing orders remain in the database without being exposed to
  customer accounts.
- To create or reset the admin account, set ADMIN_PASSWORD before running
  `python -m flask --app app init-db`. The password must be at least 12
  characters. This also disables the starter project's known legacy password.
  The command creates starter categories and products when missing.
- ADMIN_USERNAME defaults to "owner" and can be overridden before init-db.
- Run the focused account, order privacy and variant tests with
  `python -m unittest discover -s tests -v`.

Google customer sign-in (optional)
- In Google Cloud Console, configure an OAuth consent screen and create a
  Web application OAuth client.
- For local development, add `http://127.0.0.1:5000` as an authorised
  JavaScript origin and `http://127.0.0.1:5000/login/google/callback` as an
  authorised redirect URI.
- Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in the same PowerShell terminal
  before running `python app.py`. Keep the client secret private; do not paste it
  into source code or commit it.
- If those variables are not set, Google sign-in stays disabled. Mobile/email
  customer accounts work independently; checkout requires a customer account.

Password reset email (optional)
- Configure an SMTP sender before starting the app:

   $env:SMTP_HOST = "smtp.gmail.com"
   $env:SMTP_PORT = "587"
   $env:SMTP_USE_TLS = "true"
   $env:SMTP_USER = "your-sender@gmail.com"
   $env:SMTP_PASSWORD = "your-private-mail-app-password"
   $env:SMTP_FROM = "SAARA SUPER MART <your-sender@gmail.com>"

- For Gmail, use an app password where supported; never put the password in
  source code or commit it. The reset URL expires after one hour. Accounts
  without email cannot use email recovery and should contact the store.

Timed promotion (optional)
- A countdown is shown only for a configured limited-time promotion. Set both
  values in PowerShell before starting the app:

   $env:PROMOTION_LABEL = "Your actual offer"
   $env:PROMOTION_ENDS_AT = "2026-12-24T18:00:00+05:30"

- Use the offer's real expiry and include the correct timezone offset. Leave
  these unset for evergreen offers.

Customer account paths
- Sign in: /sign-in
- Registration: /register
- Forgot password: /forgot-password
- My account and addresses: /account
- My orders and tracking: /account/orders

Store contact
SAARA SUPER MART
35/1, Dr. Radha Krishnan Rd, Teachers Colony, Erode, Tamil Nadu 638011
Phone / WhatsApp: 08675743929
