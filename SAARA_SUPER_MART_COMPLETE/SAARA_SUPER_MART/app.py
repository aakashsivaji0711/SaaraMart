import os
import re
import secrets
import csv
import io
import math
from pathlib import Path
from functools import wraps, lru_cache
from datetime import datetime
from email.message import EmailMessage
import smtplib
from urllib.parse import quote, urlsplit
from flask import Flask, Response, render_template, request, redirect, url_for, session, flash, abort
from flask_sqlalchemy import SQLAlchemy
from authlib.integrations.flask_client import OAuth
from authlib.integrations.base_client.errors import OAuthError
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from click import ClickException
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

BASE = Path(__file__).resolve().parent
app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL") or "sqlite:///" + str(BASE / "saara.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
db = SQLAlchemy(app)
oauth = OAuth(app)
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET:
    oauth.register(
        name="google",
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )

SHOP_PHONE = "08675743929"
SHOP_WHATSAPP = "918675743929"
SHOP_UPI_ID = os.getenv("SHOP_UPI_ID", "8675743929@ibl").strip()
SHOP_ADDRESS = "35/1, Dr. Radha Krishnan Rd, Teachers Colony, Erode, Tamil Nadu 638011"
DELIVERY_FEE = 30
FREE_DELIVERY_MINIMUM = 499
CATEGORIES = [
    "Fruits & Vegetables", "Rice & Grains", "Dairy Products",
    "Snacks & Biscuits", "Beverages", "Cooking Essentials",
    "Personal Care", "Household Cleaning", "Frozen Foods", "Bakery Products",
]
ORDER_STATUSES = ("Placed", "Confirmed", "Packed", "Out for delivery", "Delivered", "Cancelled")
ORDER_PROGRESS = {"Placed": 0, "Confirmed": 1, "Processing": 1, "Packed": 2,
                  "Out for delivery": 3, "Delivered": 4}
VARIANT_UNITS = ("kg", "g", "L", "ml", "pcs", "packet", "box", "dozen")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PROMOTION_LABEL = os.getenv("PROMOTION_LABEL", "").strip()
PROMOTION_ENDS_AT = os.getenv("PROMOTION_ENDS_AT", "").strip()
LEGACY_ADMIN_PASSWORD = "ChangeMe123!"

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    category = db.Column(db.String(80), nullable=False)
    description = db.Column(db.Text, default="")
    price = db.Column(db.Float, nullable=False)
    stock = db.Column(db.Integer, default=0)
    image_url = db.Column(db.String(500), default="")
    featured = db.Column(db.Boolean, default=False)
    discount_percent = db.Column(db.Integer, default=0, nullable=False)
    unit = db.Column(db.String(20), default="piece", nullable=False)
    variants = db.relationship("ProductVariant", back_populates="product",
                              cascade="all, delete-orphan", order_by="ProductVariant.id")

    @property
    def active_variants(self):
        return [variant for variant in self.variants if variant.enabled]

    @property
    def starting_price(self):
        prices = [variant.sale_price for variant in self.active_variants]
        return min(prices) if prices else None

    @property
    def default_variant(self):
        available = [variant for variant in self.active_variants if variant.stock > 0]
        choices = available or self.active_variants
        return min(choices, key=lambda variant: variant.sale_price) if choices else None

class ProductVariant(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False, index=True)
    label = db.Column(db.String(50), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    unit = db.Column(db.String(20), nullable=False)
    price = db.Column(db.Float, nullable=False)
    stock = db.Column(db.Integer, nullable=False, default=0)
    discount_percent = db.Column(db.Integer, nullable=False, default=0)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    product = db.relationship("Product", back_populates="variants")

    @property
    def sale_price(self):
        return self.price * (1 - self.discount_percent / 100)

class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)

class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer_account.id"), nullable=True, index=True)
    customer_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    address = db.Column(db.Text, nullable=False)
    items = db.Column(db.Text, nullable=False)
    total = db.Column(db.Float, nullable=False)
    payment_method = db.Column(db.String(30), default="COD")
    payment_status = db.Column(db.String(30), default="Pending")
    status = db.Column(db.String(30), default="Placed")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    customer = db.relationship("Customer", back_populates="orders")
    order_lines = db.relationship("OrderItem", back_populates="order",
                                  cascade="all, delete-orphan", order_by="OrderItem.id")

class OrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("order.id"), nullable=False, index=True)
    product_id = db.Column(db.Integer, nullable=True)
    variant_id = db.Column(db.Integer, nullable=True)
    product_name = db.Column(db.String(120), nullable=False)
    product_image = db.Column(db.String(500), default="")
    variant_label = db.Column(db.String(50), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(db.Float, nullable=False)
    line_total = db.Column(db.Float, nullable=False)
    order = db.relationship("Order", back_populates="order_lines")

class Admin(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)

class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    __tablename__ = "customer_account"
    google_sub = db.Column(db.String(255), unique=True, nullable=True)
    mobile_number = db.Column(db.String(20), unique=True, nullable=True, index=True)
    email = db.Column(db.String(255), unique=True, nullable=True)
    name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=True)
    password_reset_nonce = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    orders = db.relationship("Order", back_populates="customer")
    addresses = db.relationship("CustomerAddress", back_populates="customer",
                                cascade="all, delete-orphan", order_by="CustomerAddress.id")

class CustomerAddress(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer_account.id"), nullable=False, index=True)
    label = db.Column(db.String(50), nullable=False, default="Home")
    recipient_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    address = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    customer = db.relationship("Customer", back_populates="addresses")

def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            return redirect(url_for("owner_login"))
        return fn(*args, **kwargs)
    return wrapped

def customer_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        customer_id = session.get("customer_id")
        if not customer_id or not db.session.get(Customer, customer_id):
            session.pop("customer_id", None)
            session["post_login_next"] = request.full_path.rstrip("?")
            flash("Please sign in to continue to your account and orders.", "info")
            return redirect(url_for("sign_in"))
        return fn(*args, **kwargs)
    return wrapped

def normalize_phone(value):
    digits = "".join(character for character in (value or "") if character in "0123456789")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    if not 10 <= len(digits) <= 15:
        return None
    return "+" + digits

def valid_email(value):
    return bool(value and len(value) <= 255 and EMAIL_PATTERN.fullmatch(value))

def safe_next_url(value):
    parsed = urlsplit(value) if value else None
    if (parsed and value.startswith("/") and not value.startswith("//")
            and not parsed.scheme and not parsed.netloc and "\\" not in value):
        return value
    return url_for("account")

def reset_serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="saara-customer-password-reset")

@lru_cache(maxsize=1)
def promotion_deadline_ms():
    if not PROMOTION_LABEL or not PROMOTION_ENDS_AT:
        return None
    try:
        deadline = datetime.fromisoformat(PROMOTION_ENDS_AT)
    except ValueError:
        app.logger.warning("PROMOTION_ENDS_AT must be timezone-aware ISO 8601.")
        return None
    if deadline.tzinfo is None:
        app.logger.warning("PROMOTION_ENDS_AT must include a timezone offset.")
        return None
    if deadline <= datetime.now(deadline.tzinfo):
        return None
    return int(deadline.timestamp() * 1000)

def send_password_reset_email(customer, reset_url):
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip()
    if not host or not sender:
        raise RuntimeError("Password reset email is not configured.")
    message = EmailMessage()
    message["Subject"] = "Reset your SAARA SUPER MART password"
    message["From"] = sender
    message["To"] = customer.email
    message.set_content(
        "We received a request to reset your SAARA SUPER MART password.\n\n"
        f"Use this link within 60 minutes: {reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )
    port = int(os.getenv("SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=15) as smtp:
        if os.getenv("SMTP_USE_TLS", "true").lower() in ("1", "true", "yes"):
            smtp.starttls()
        username = os.getenv("SMTP_USER", "")
        password = os.getenv("SMTP_PASSWORD", "")
        if username:
            smtp.login(username, password)
        smtp.send_message(message)

def sync_product_inventory(product):
    variants = [variant for variant in product.variants if variant.enabled]
    product.stock = sum(variant.stock for variant in variants)
    if variants:
        first = variants[0]
        product.price = first.price
        product.unit = first.unit

def restore_order_inventory(order):
    for line in order.order_lines:
        variant = db.session.get(ProductVariant, line.variant_id) if line.variant_id else None
        if variant:
            variant.stock += line.quantity
            sync_product_inventory(variant.product)

def get_cart():
    cart = session.get("cart", {})
    if session.get("cart_version") != 2:
        migrated_cart = {}
        for product_id, quantity in cart.items():
            if not str(product_id).isdigit():
                continue
            product = db.session.get(Product, int(product_id))
            if product:
                available = sorted(product.active_variants, key=lambda variant: variant.id)
                if available:
                    variant_id = str(available[0].id)
                    migrated_cart[variant_id] = migrated_cart.get(variant_id, 0) + max(0, int(quantity))
        cart = migrated_cart
        session["cart"] = cart
        session["cart_version"] = 2
    products, total, count = [], 0, 0
    for variant_id, qty in cart.items():
        if not str(variant_id).isdigit():
            continue
        variant = db.session.get(ProductVariant, int(variant_id))
        quantity = max(0, int(qty))
        if not variant or quantity == 0:
            continue
        price = variant.sale_price
        subtotal = price * quantity
        products.append({"product": variant.product, "variant": variant, "qty": quantity,
                         "unit_price": price, "subtotal": subtotal})
        total += subtotal
        count += quantity
    return products, total, count

def delivery_fee(subtotal):
    return 0 if subtotal >= FREE_DELIVERY_MINIMUM or subtotal == 0 else DELIVERY_FEE

def format_order_number(order):
    return f"SSM-{order.created_at:%Y%m%d}-{order.id:04d}"

def whatsapp_order_url(order):
    phone = "".join(character for character in order.phone if character.isdigit())
    if len(phone) == 10:
        phone = "91" + phone
    elif len(phone) == 11 and phone.startswith("0"):
        phone = "91" + phone[1:]
    if len(phone) < 10:
        return ""
    message = f"Hello {order.customer_name}, this is SAARA SUPER MART about your order {format_order_number(order)}."
    return f"https://wa.me/{phone}?text={quote(message)}"

def filtered_orders(search="", status=""):
    query = Order.query
    if search:
        filters = [
            Order.customer_name.ilike(f"%{search}%"),
            Order.phone.ilike(f"%{search}%"),
            Order.address.ilike(f"%{search}%"),
            Order.items.ilike(f"%{search}%"),
        ]
        order_id = search.rsplit("-", 1)[-1]
        if order_id.isdigit():
            filters.append(Order.id == int(order_id))
        query = query.filter(db.or_(*filters))
    if status in ORDER_STATUSES:
        query = query.filter(db.func.lower(Order.status) == status.lower())
    return query.order_by(Order.created_at.desc()).all()

def get_categories():
    if not inspect(db.engine).has_table("category"):
        return CATEGORIES
    names = [name for (name,) in db.session.query(Category.name).order_by(Category.id).all()]
    return names or CATEGORIES

@app.context_processor
def inject_globals():
    _, _, cart_count = get_cart()
    customer_id = session.get("customer_id")
    current_customer = db.session.get(Customer, customer_id) if customer_id else None
    return dict(cart_count=cart_count, shop_phone=SHOP_PHONE,
                shop_whatsapp=SHOP_WHATSAPP, shop_address=SHOP_ADDRESS,
                wishlist=session.get("wishlist", []),
                categories=get_categories(),
                free_delivery_minimum=FREE_DELIVERY_MINIMUM,
                delivery_charge=DELIVERY_FEE,
                current_customer=current_customer,
                current_customer_logged_in=bool(current_customer),
                format_order_number=format_order_number,
                promotion_label=PROMOTION_LABEL,
                promotion_deadline=promotion_deadline_ms(),
                google_login_enabled=bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET))

@app.context_processor
def inject_csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return {"csrf_token": session["_csrf_token"]}

@app.before_request
def protect_post_requests():
    if request.method == "POST":
        expected = session.get("_csrf_token", "")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, supplied):
            abort(400, description="Invalid or missing security token.")

@app.route("/")
def home():
    products = Product.query.order_by(Product.featured.desc(), Product.name).all()
    return render_template("index.html", products=products, categories=get_categories())

@app.route("/shop")
def shop():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    query = Product.query
    if q:
        query = query.filter(db.or_(Product.name.ilike(f"%{q}%"),
                                    Product.description.ilike(f"%{q}%"),
                                    Product.category.ilike(f"%{q}%")))
    if category:
        query = query.filter(Product.category == category)
    return render_template("shop.html", products=query.order_by(Product.name).all(), q=q, category=category)

@app.route("/product/<int:product_id>")
def product_detail(product_id):
    product = db.get_or_404(Product, product_id)
    return render_template("product.html", product=product)

@app.route("/cart/add/<int:product_id>", methods=["POST"])
def add_to_cart(product_id):
    product = db.get_or_404(Product, product_id)
    raw_variant_id = request.form.get("variant_id", "").strip()
    if raw_variant_id:
        try:
            variant_id = int(raw_variant_id)
        except ValueError:
            flash("Choose a valid product size.", "error")
            return redirect(request.referrer or url_for("product_detail", product_id=product.id))
        variant = db.session.get(ProductVariant, variant_id)
    else:
        variant = product.default_variant
    if not variant or variant.product_id != product.id or not variant.enabled:
        flash("Choose an available product size before adding it to your bag.", "error")
        return redirect(request.referrer or url_for("product_detail", product_id=product.id))
    try:
        qty = max(1, int(request.form.get("qty", 1)))
    except (TypeError, ValueError):
        flash("Enter a valid quantity.", "error")
        return redirect(request.referrer or url_for("shop"))
    cart = session.get("cart", {})
    variant_key = str(variant.id)
    already_added = int(cart.get(variant_key, 0))
    if variant.stock < already_added + qty:
        flash("Insufficient stock available.", "error")
    else:
        cart[variant_key] = already_added + qty
        session["cart"] = cart
        session["cart_version"] = 2
        flash("Product added to cart.", "success")
    if request.form.get("next") == "checkout":
        return redirect(url_for("checkout"))
    return redirect(request.referrer or url_for("shop"))

@app.route("/wishlist/toggle/<int:product_id>", methods=["POST"])
def toggle_wishlist(product_id):
    db.get_or_404(Product, product_id)
    saved = set(session.get("wishlist", []))
    key = str(product_id)
    if key in saved:
        saved.remove(key)
        flash("Removed from your wishlist.", "info")
    else:
        saved.add(key)
        flash("Added to your wishlist.", "success")
    session["wishlist"] = sorted(saved)
    return redirect(request.referrer or url_for("shop"))

@app.route("/wishlist")
def wishlist_page():
    saved_ids = [int(item) for item in session.get("wishlist", []) if str(item).isdigit()]
    products = Product.query.filter(Product.id.in_(saved_ids)).all() if saved_ids else []
    products.sort(key=lambda product: saved_ids.index(product.id))
    return render_template("wishlist.html", products=products)

@app.route("/cart")
def cart_page():
    items, total, _ = get_cart()
    lines = ["Hello SAARA SUPER MART, I would like to order:"]
    lines.extend(f"- {item['product'].name} ({item['variant'].label}) × {item['qty']} — ₹{item['subtotal']:.2f}" for item in items)
    fee = delivery_fee(total)
    lines.extend([f"Subtotal: ₹{total:.2f}", f"Delivery: {'FREE' if fee == 0 else f'₹{fee:.2f}'}",
                  f"Estimated total: ₹{total + fee:.2f}"])
    whatsapp_url = f"https://wa.me/{SHOP_WHATSAPP}?text={quote(chr(10).join(lines))}"
    return render_template("cart.html", items=items, total=total, whatsapp_url=whatsapp_url)

@app.route("/cart/update", methods=["POST"])
def update_cart():
    cart = session.get("cart", {})
    variant_key = request.form.get("variant_id", "")
    try:
        qty = int(request.form.get("qty", 1))
    except (TypeError, ValueError):
        flash("Enter a valid quantity.", "error")
        return redirect(url_for("cart_page"))
    if variant_key in cart:
        if qty <= 0:
            cart.pop(variant_key, None)
        else:
            variant = db.session.get(ProductVariant, int(variant_key)) if variant_key.isdigit() else None
            if not variant or not variant.enabled or qty > variant.stock:
                flash("The requested quantity is not available.", "error")
            else:
                cart[variant_key] = qty
    session["cart"] = cart
    session["cart_version"] = 2
    return redirect(url_for("cart_page"))

@app.route("/checkout", methods=["GET", "POST"])
@customer_required
def checkout():
    items, total, _ = get_cart()
    if not items:
        flash("Your cart is empty.", "error")
        return redirect(url_for("shop"))
    fee = delivery_fee(total)
    grand_total = total + fee
    customer = db.session.get(Customer, session["customer_id"])
    if request.method == "POST":
        saved_address_id = request.form.get("saved_address_id", type=int)
        saved_address = CustomerAddress.query.filter_by(
            id=saved_address_id, customer_id=customer.id
        ).first() if saved_address_id else None
        if saved_address_id and not saved_address:
            flash("That saved address is not available in your account.", "error")
            return render_template("checkout.html", items=items, total=total, fee=fee,
                                   grand_total=grand_total, customer=customer)
        name = request.form.get("name", "").strip()
        phone_value = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        if saved_address:
            name = name or saved_address.recipient_name
            phone_value = phone_value or saved_address.phone
            address = address or saved_address.address
        phone = normalize_phone(phone_value)
        method = request.form.get("payment_method", "COD")
        if not name or not phone or not address or len(name) > 120 or len(address) > 2000:
            flash("Please complete all customer details.", "error")
            return render_template("checkout.html", items=items, total=total, fee=fee,
                                   grand_total=grand_total, customer=customer)
        if method not in ("COD", "UPI"):
            method = "COD"
        for item in items:
            if not item["variant"].enabled or item["variant"].stock < item["qty"]:
                flash(f"Not enough stock for {item['product'].name} ({item['variant'].label}).", "error")
                return redirect(url_for("cart_page"))
        existing_phone = Customer.query.filter(
            Customer.mobile_number == phone, Customer.id != customer.id
        ).first()
        if existing_phone:
            flash("That phone number belongs to another customer account. Update it from your profile first.", "error")
            return render_template("checkout.html", items=items, total=total, fee=fee,
                                   grand_total=grand_total, customer=customer)
        customer.name = name
        customer.mobile_number = phone
        summary = "; ".join(
            f"{x['product'].name} ({x['variant'].label}) × {x['qty']} @ ₹{x['unit_price']:.2f}"
            for x in items
        )
        order = Order(customer_id=customer.id, customer_name=name, phone=phone,
                      address=address, items=summary,
                      total=grand_total, payment_method=method,
                      payment_status="Awaiting manual confirmation" if method == "UPI" else "Pending")
        for item in items:
            variant = item["variant"]
            variant.stock -= item["qty"]
            sync_product_inventory(item["product"])
            order.order_lines.append(OrderItem(
                product_id=item["product"].id,
                variant_id=variant.id,
                product_name=item["product"].name,
                product_image=item["product"].image_url or "",
                variant_label=variant.label,
                quantity=item["qty"],
                unit_price=item["unit_price"],
                line_total=item["subtotal"],
            ))
        if not CustomerAddress.query.filter_by(
            customer_id=customer.id, address=address, phone=phone
        ).first():
            customer.addresses.append(CustomerAddress(
                label="Home", recipient_name=name, phone=phone, address=address
            ))
        db.session.add(order)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Your customer details changed in another request. Please review them and try again.", "error")
            return render_template("checkout.html", items=items, total=total, fee=fee,
                                   grand_total=grand_total, customer=customer)
        session["cart"] = {}
        session["cart_version"] = 2
        if method == "UPI":
            # UPI intent only; payment is NOT verified by this application.
            if SHOP_UPI_ID:
                from urllib.parse import quote
                uri = f"upi://pay?pa={quote(SHOP_UPI_ID)}&pn=SAARA%20SUPER%20MART&am={grand_total:.2f}&cu=INR&tn=Order%20{order.id}"
                return render_template("upi_payment.html", order=order, upi_uri=uri)
        return render_template("order_success.html", order=order)
    return render_template("checkout.html", items=items, total=total, fee=fee,
                           grand_total=grand_total, customer=customer)

@app.route("/track-order")
@customer_required
def track_order():
    return redirect(url_for("customer_orders"))

@app.route("/sign-in")
def sign_in():
    if session.get("customer_id"):
        return redirect(url_for("account"))
    return render_template("sign_in.html", next_url=session.get("post_login_next", ""))

@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("customer_id"):
        return redirect(url_for("account"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = normalize_phone(request.form.get("phone", ""))
        email = request.form.get("email", "").strip().lower() or None
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if not name or len(name) > 120 or not phone:
            flash("Enter your name and a valid mobile number.", "error")
        elif email and not valid_email(email):
            flash("Enter a valid email address or leave it blank.", "error")
        elif len(password) < 10 or len(password) > 256:
            flash("Choose a password between 10 and 256 characters.", "error")
        elif password != confirm:
            flash("The passwords do not match.", "error")
        elif Customer.query.filter_by(mobile_number=phone).first():
            flash("An account already uses that mobile number. Please sign in instead.", "error")
        elif email and Customer.query.filter_by(email=email).first():
            flash("An account already uses that email. Please sign in instead.", "error")
        else:
            customer = Customer(
                name=name, mobile_number=phone, email=email,
                password_hash=generate_password_hash(password),
            )
            db.session.add(customer)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("An account already uses that mobile number or email. Please sign in instead.", "error")
                return render_template("register.html")
            next_url = session.pop("post_login_next", "")
            cart = session.get("cart", {})
            wishlist = session.get("wishlist", [])
            cart_version = session.get("cart_version", 2)
            session.clear()
            session["customer_id"] = customer.id
            session["cart"] = cart
            session["cart_version"] = cart_version
            session["wishlist"] = wishlist
            flash("Your SAARA account is ready.", "success")
            return redirect(safe_next_url(next_url))
    return render_template("register.html")

@app.route("/login", methods=["POST"])
def customer_login():
    identifier = request.form.get("identifier", "").strip()
    password = request.form.get("password", "")
    customer = None
    if "@" in identifier:
        customer = Customer.query.filter_by(email=identifier.lower()).first()
    else:
        phone = normalize_phone(identifier)
        if phone:
            customer = Customer.query.filter_by(mobile_number=phone).first()
    if (len(password) > 256 or not customer or not customer.password_hash
            or not check_password_hash(customer.password_hash, password)):
        flash("Invalid mobile/email or password.", "error")
        return redirect(url_for("sign_in"))
    next_url = request.form.get("next", "") or session.pop("post_login_next", "")
    cart = session.get("cart", {})
    wishlist = session.get("wishlist", [])
    cart_version = session.get("cart_version", 2)
    session.clear()
    session["customer_id"] = customer.id
    session["cart"] = cart
    session["cart_version"] = cart_version
    session["wishlist"] = wishlist
    flash("Signed in successfully.", "success")
    return redirect(safe_next_url(next_url))

@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        customer = Customer.query.filter_by(email=email).first() if email else None
        if customer and customer.email:
            nonce = secrets.token_urlsafe(32)
            previous_nonce = customer.password_reset_nonce
            customer.password_reset_nonce = nonce
            db.session.commit()
            token = reset_serializer().dumps({
                "email": customer.email,
                "nonce": nonce,
            })
            reset_url = url_for("reset_password", token=token, _external=True)
            try:
                send_password_reset_email(customer, reset_url)
            except (OSError, RuntimeError, smtplib.SMTPException, ValueError):
                customer.password_reset_nonce = previous_nonce
                db.session.commit()
                app.logger.exception("Unable to deliver customer password reset email.")
        flash("If an account with that email exists and email delivery is configured, a reset link will be sent.", "info")
    return render_template("forgot_password.html")

@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    try:
        payload = reset_serializer().loads(token, max_age=3600)
    except (BadSignature, SignatureExpired):
        abort(400, description="This password reset link is invalid or has expired.")
    if not isinstance(payload, dict) or not payload.get("email"):
        abort(400, description="This password reset link is invalid or has expired.")
    customer = Customer.query.filter_by(email=payload["email"]).first_or_404()
    if not customer.password_reset_nonce or not secrets.compare_digest(
        customer.password_reset_nonce, str(payload.get("nonce", ""))
    ):
        abort(400, description="This password reset link has already been used or is no longer valid.")
    if request.method == "POST":
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if len(password) < 10 or len(password) > 256:
            flash("Choose a password between 10 and 256 characters.", "error")
        elif password != confirm:
            flash("The passwords do not match.", "error")
        else:
            customer.password_hash = generate_password_hash(password)
            customer.password_reset_nonce = None
            db.session.commit()
            flash("Your password has been updated. Please sign in.", "success")
            return redirect(url_for("sign_in"))
    return render_template("reset_password.html")

@app.route("/account")
@customer_required
def account():
    customer = db.session.get(Customer, session["customer_id"])
    return render_template("account.html", customer=customer)

@app.route("/account/profile", methods=["POST"])
@customer_required
def update_customer_profile():
    customer = db.session.get(Customer, session["customer_id"])
    name = request.form.get("name", "").strip()
    phone = normalize_phone(request.form.get("phone", ""))
    email = request.form.get("email", "").strip().lower() or None
    duplicate_phone = Customer.query.filter(
        Customer.mobile_number == phone, Customer.id != customer.id
    ).first() if phone else None
    duplicate_email = Customer.query.filter(
        Customer.email == email, Customer.id != customer.id
    ).first() if email else None
    if not name or len(name) > 120 or not phone:
        flash("Enter a name and a valid mobile number.", "error")
    elif email and not valid_email(email):
        flash("Enter a valid email address or leave it blank.", "error")
    elif duplicate_phone or duplicate_email:
        flash("That mobile number or email is already used by another account.", "error")
    else:
        customer.name, customer.mobile_number, customer.email = name, phone, email
        try:
            db.session.commit()
            flash("Your profile has been updated.", "success")
        except IntegrityError:
            db.session.rollback()
            flash("That mobile number or email is already used by another account.", "error")
    return redirect(url_for("account"))

@app.route("/account/password", methods=["POST"])
@customer_required
def update_customer_password():
    customer = db.session.get(Customer, session["customer_id"])
    current_password = request.form.get("current_password", "")
    password = request.form.get("password", "")
    if customer.password_hash and not check_password_hash(customer.password_hash, current_password):
        flash("Your current password is incorrect.", "error")
    elif len(password) < 10 or len(password) > 256:
        flash("Choose a password between 10 and 256 characters.", "error")
    elif password != request.form.get("confirm_password", ""):
        flash("The passwords do not match.", "error")
    else:
        customer.password_hash = generate_password_hash(password)
        customer.password_reset_nonce = None
        db.session.commit()
        flash("Your password has been changed.", "success")
    return redirect(url_for("account"))

@app.route("/account/addresses", methods=["POST"])
@customer_required
def add_customer_address():
    customer = db.session.get(Customer, session["customer_id"])
    label = request.form.get("label", "Home").strip()[:50] or "Home"
    recipient = request.form.get("recipient_name", "").strip()
    phone = normalize_phone(request.form.get("phone", ""))
    address = request.form.get("address", "").strip()
    if len(customer.addresses) >= 10:
        flash("You can save up to 10 delivery addresses.", "error")
    elif not recipient or len(recipient) > 120 or not phone or not address or len(address) > 2000:
        flash("Enter a recipient, valid phone number and delivery address.", "error")
    else:
        customer.addresses.append(CustomerAddress(
            label=label, recipient_name=recipient, phone=phone, address=address
        ))
        db.session.commit()
        flash("Delivery address saved.", "success")
    return redirect(url_for("account"))

@app.route("/account/addresses/<int:address_id>/delete", methods=["POST"])
@customer_required
def delete_customer_address(address_id):
    address = CustomerAddress.query.filter_by(
        id=address_id, customer_id=session["customer_id"]
    ).first_or_404()
    db.session.delete(address)
    db.session.commit()
    flash("Delivery address removed.", "info")
    return redirect(url_for("account"))

@app.route("/account/orders")
@customer_required
def customer_orders():
    orders = Order.query.filter_by(customer_id=session["customer_id"]).order_by(Order.created_at.desc()).all()
    return render_template("account_orders.html", orders=orders, format_order_number=format_order_number)

def customer_order_or_404(order_id):
    return Order.query.filter_by(id=order_id, customer_id=session["customer_id"]).first_or_404()

@app.route("/account/orders/<int:order_id>")
@customer_required
def customer_order_detail(order_id):
    order = customer_order_or_404(order_id)
    status_steps = ("Placed", "Confirmed", "Packed", "Out for delivery", "Delivered")
    status_aliases = {"Processing": "Confirmed"}
    display_status = status_aliases.get(order.status, order.status)
    progress_index = status_steps.index(display_status) if display_status in status_steps else -1
    return render_template(
        "account_order_detail.html", order=order, status_steps=status_steps,
        progress_index=progress_index, format_order_number=format_order_number,
    )

@app.route("/account/orders/<int:order_id>/cancel", methods=["POST"])
@customer_required
def cancel_customer_order(order_id):
    order = customer_order_or_404(order_id)
    if order.status != "Placed":
        flash("This order can no longer be cancelled online. Please contact the store for help.", "error")
        return redirect(url_for("customer_order_detail", order_id=order.id))
    restore_order_inventory(order)
    order.status = "Cancelled"
    db.session.commit()
    flash("Your order has been cancelled.", "info")
    return redirect(url_for("customer_order_detail", order_id=order.id))

@app.route("/account/orders/<int:order_id>/invoice")
@customer_required
def customer_order_invoice(order_id):
    order = customer_order_or_404(order_id)
    return render_template(
        "account_invoice.html", order=order,
        order_number=format_order_number(order),
    )

@app.route("/login/google")
def google_login():
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET):
        flash("Google sign-in is not configured yet. Please continue as a guest or contact the store.", "info")
        return redirect(url_for("sign_in"))
    redirect_uri = url_for("google_callback", _external=True)
    return oauth.google.authorize_redirect(redirect_uri)

@app.route("/login/google/callback")
def google_callback():
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET):
        flash("Google sign-in is not configured yet.", "error")
        return redirect(url_for("sign_in"))
    try:
        token = oauth.google.authorize_access_token()
    except OAuthError:
        app.logger.warning("Google sign-in was not completed successfully.")
        flash("Google sign-in could not be completed. Please try again.", "error")
        return redirect(url_for("sign_in"))
    user_info = token.get("userinfo")
    if not user_info or not user_info.get("sub") or not user_info.get("email") or not user_info.get("email_verified"):
        flash("Google did not provide a verified email address. Please try another account.", "error")
        return redirect(url_for("sign_in"))

    customer = Customer.query.filter_by(google_sub=user_info["sub"]).first()
    if not customer:
        existing_email = Customer.query.filter_by(email=user_info["email"].lower()).first()
        if existing_email and existing_email.google_sub:
            flash("That Google account is already linked to a different customer profile.", "error")
            return redirect(url_for("sign_in"))
        customer = existing_email or Customer(
            email=user_info["email"].lower(),
            name=(user_info.get("name") or user_info["email"]).strip()[:120],
        )
        customer.google_sub = user_info["sub"]
        if not existing_email:
            db.session.add(customer)
    else:
        customer.email = user_info["email"].lower()
        customer.name = (user_info.get("name") or customer.name).strip()[:120]
    db.session.commit()

    cart = session.get("cart", {})
    wishlist = session.get("wishlist", [])
    cart_version = session.get("cart_version", 2)
    next_url = session.pop("post_login_next", "")
    session.clear()
    session["cart"] = cart
    session["cart_version"] = cart_version
    session["wishlist"] = wishlist
    session["customer_id"] = customer.id
    flash("Signed in successfully.", "success")
    return redirect(safe_next_url(next_url))

@app.route("/account/logout", methods=["POST"])
def customer_logout():
    if not session.get("customer_id"):
        return redirect(url_for("sign_in"))
    session.pop("customer_id", None)
    session.pop("post_login_next", None)
    flash("You have been signed out.", "info")
    return redirect(url_for("sign_in"))

# Secret admin URL; old public /admin paths are not exposed.
@app.route("/saara-owner-panel", methods=["GET", "POST"])
def owner_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        admin = Admin.query.filter_by(username=username).first()
        if admin and check_password_hash(admin.password_hash, password):
            if check_password_hash(admin.password_hash, LEGACY_ADMIN_PASSWORD):
                flash("The legacy admin password is disabled. Set ADMIN_PASSWORD and rerun the init-db command.", "error")
                return render_template("admin/login.html")
            session.clear()
            session["admin_id"] = admin.id
            return redirect(url_for("admin_dashboard"))
        flash("Invalid admin username or password.", "error")
    return render_template("admin/login.html")

@app.route("/owner-dashboard")
@admin_required
def admin_dashboard():
    sales = db.session.query(db.func.coalesce(db.func.sum(Order.total), 0)).filter(
        Order.status != "Cancelled"
    ).scalar()
    return render_template("admin/dashboard.html",
                           products=Product.query.order_by(Product.id.desc()).all(),
                           orders=Order.query.order_by(Order.created_at.desc()).all(),
                           sales=sales)

@app.route("/owner-products", methods=["GET", "POST"])
@admin_required
def admin_products():
    if request.method == "POST":
        try:
            product_id = request.form.get("product_id", type=int)
            name = request.form["name"].strip()
            category = request.form["category"].strip()
            description = request.form.get("description", "").strip()
            if not name or len(name) > 120 or category not in get_categories():
                raise ValueError
            image_url = request.form.get("image_url", "").strip()
            image = request.files.get("image")
            if image and image.filename:
                filename = secure_filename(image.filename)
                if not filename or Path(filename).suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
                    flash("Upload a JPG, PNG or WebP product image.", "error")
                    return redirect(url_for("admin_products"))
                upload_dir = BASE / "static" / "uploads"
                upload_dir.mkdir(parents=True, exist_ok=True)
                stored_name = f"{secrets.token_hex(8)}-{filename}"
                image.save(upload_dir / stored_name)
                image_url = url_for("static", filename=f"uploads/{stored_name}")
            product = db.session.get(Product, product_id) if product_id else Product()
            if not product:
                abort(404)
            product.name = name
            product.category = category
            product.description = description
            product.image_url = image_url or product.image_url
            product.featured = bool(request.form.get("featured"))
            if not product_id:
                amount = float(request.form["variant_amount"])
                unit = request.form["variant_unit"].strip()
                price = float(request.form["variant_price"])
                stock = int(request.form["variant_stock"])
                discount = int(request.form.get("variant_discount_percent", 0))
                label = request.form.get("variant_label", "").strip()
                if (not math.isfinite(amount) or not math.isfinite(price)
                        or amount <= 0 or price <= 0 or stock < 0 or not 0 <= discount <= 90):
                    raise ValueError
                if unit not in VARIANT_UNITS:
                    raise ValueError
                if not label:
                    label = f"{amount:g} {unit}"
                if len(label) > 50:
                    raise ValueError
                product.price, product.stock, product.unit = price, stock, unit
                product.discount_percent = discount
                db.session.add(product)
                db.session.flush()
                product.variants.append(ProductVariant(
                    label=label, amount=amount, unit=unit, price=price,
                    stock=stock, discount_percent=discount, enabled=True,
                ))
            db.session.commit()
            flash("Product saved.", "success")
        except (KeyError, TypeError, ValueError):
            db.session.rollback()
            flash("Enter valid product details and, for new products, a valid first variant.", "error")
        return redirect(url_for("admin_products"))
    return render_template("admin/products.html", products=Product.query.order_by(Product.id.desc()).all())

@app.route("/owner-products/<int:product_id>/variants", methods=["POST"])
@admin_required
def add_product_variant(product_id):
    product = db.get_or_404(Product, product_id)
    try:
        amount = float(request.form.get("amount", ""))
        price = float(request.form.get("price", ""))
        stock = int(request.form.get("stock", ""))
        discount = int(request.form.get("discount_percent", 0))
        unit = request.form.get("unit", "")
        label = request.form.get("label", "").strip()
        if (not math.isfinite(amount) or not math.isfinite(price)
                or amount <= 0 or price <= 0 or stock < 0
                or not 0 <= discount <= 90 or unit not in VARIANT_UNITS):
            raise ValueError
        if not label:
            label = f"{amount:g} {unit}"
        if len(label) > 50:
            raise ValueError
        product.variants.append(ProductVariant(
            label=label, amount=amount, unit=unit, price=price,
            stock=stock, discount_percent=discount, enabled=True,
        ))
        db.session.flush()
        sync_product_inventory(product)
        db.session.commit()
        flash("Product variant added.", "success")
    except (TypeError, ValueError):
        db.session.rollback()
        flash("Enter a valid unit, size, price, stock and discount for the variant.", "error")
    return redirect(url_for("admin_products"))

@app.route("/owner-products/<int:product_id>/variants/<int:variant_id>/update", methods=["POST"])
@admin_required
def update_product_variant(product_id, variant_id):
    product = db.get_or_404(Product, product_id)
    variant = ProductVariant.query.filter_by(id=variant_id, product_id=product.id).first_or_404()
    try:
        amount = float(request.form.get("amount", ""))
        price = float(request.form.get("price", ""))
        stock = int(request.form.get("stock", ""))
        discount = int(request.form.get("discount_percent", 0))
        unit = request.form.get("unit", "")
        label = request.form.get("label", "").strip()
        if (not math.isfinite(amount) or not math.isfinite(price)
                or amount <= 0 or price <= 0 or stock < 0
                or not 0 <= discount <= 90 or unit not in VARIANT_UNITS):
            raise ValueError
        variant.amount = amount
        variant.label = label or f"{amount:g} {unit}"
        if len(variant.label) > 50:
            raise ValueError
        variant.unit = unit
        variant.price = price
        variant.stock = stock
        variant.discount_percent = discount
        variant.enabled = bool(request.form.get("enabled"))
        sync_product_inventory(product)
        db.session.commit()
        flash("Product variant updated.", "success")
    except (TypeError, ValueError):
        db.session.rollback()
        flash("Enter a valid unit, size, price, stock and discount for the variant.", "error")
    return redirect(url_for("admin_products"))

@app.route("/owner-products/<int:product_id>/variants/<int:variant_id>/delete", methods=["POST"])
@admin_required
def delete_product_variant(product_id, variant_id):
    product = db.get_or_404(Product, product_id)
    variant = ProductVariant.query.filter_by(id=variant_id, product_id=product.id).first_or_404()
    open_order = (
        OrderItem.query.join(Order)
        .filter(OrderItem.variant_id == variant.id, Order.status.notin_(("Delivered", "Cancelled")))
        .first()
    )
    if open_order:
        flash("This variant is referenced by an active order. Disable it or wait until the order is completed before deleting.", "error")
        return redirect(url_for("admin_products"))
    OrderItem.query.filter_by(variant_id=variant.id).update(
        {"variant_id": None}, synchronize_session=False
    )
    db.session.delete(variant)
    db.session.flush()
    sync_product_inventory(product)
    db.session.commit()
    flash("Product variant removed.", "success")
    return redirect(url_for("admin_products"))

@app.route("/owner-products/<int:product_id>/delete", methods=["POST"])
@admin_required
def delete_product(product_id):
    product = db.get_or_404(Product, product_id)
    variant_ids = [variant.id for variant in product.variants]
    open_order = (
        OrderItem.query.join(Order)
        .filter(
            OrderItem.variant_id.in_(variant_ids),
            Order.status.notin_(("Delivered", "Cancelled")),
        )
        .first()
    ) if variant_ids else None
    if open_order:
        flash("This product has an active order. Wait until it is completed before deleting the product.", "error")
        return redirect(url_for("admin_products"))
    if variant_ids:
        OrderItem.query.filter(OrderItem.variant_id.in_(variant_ids)).update(
            {"variant_id": None}, synchronize_session=False
        )
    db.session.delete(product)
    db.session.commit()
    flash("Product deleted.", "success")
    return redirect(url_for("admin_products"))

@app.route("/owner-orders")
@admin_required
def admin_orders():
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip()
    return render_template(
        "admin/orders.html",
        orders=filtered_orders(search, status),
        search=search,
        status=status,
        statuses=ORDER_STATUSES,
        format_order_number=format_order_number,
        whatsapp_order_url=whatsapp_order_url,
    )

@app.route("/owner-orders/export")
@admin_required
def export_orders():
    orders = filtered_orders(
        request.args.get("q", "").strip(),
        request.args.get("status", "").strip(),
    )
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("Order", "Date", "Customer", "Phone", "Address", "Items", "Status", "Payment", "Total"))
    for order in orders:
        writer.writerow((
            format_order_number(order), order.created_at.strftime("%Y-%m-%d %H:%M"),
            order.customer_name, order.phone, order.address, order.items,
            order.status, f"{order.payment_method} - {order.payment_status}", f"{order.total:.2f}",
        ))
    return Response(
        "\ufeff" + output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=saara-orders.csv"},
    )

@app.route("/owner-orders/<int:order_id>/invoice")
@admin_required
def order_invoice(order_id):
    order = db.get_or_404(Order, order_id)
    return render_template(
        "admin/invoice.html",
        order=order,
        order_number=format_order_number(order),
    )

@app.route("/owner-categories", methods=["GET", "POST"])
@admin_required
def admin_categories():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name or len(name) > 80:
            flash("Enter a category name between 1 and 80 characters.", "error")
        elif Category.query.filter(db.func.lower(Category.name) == name.lower()).first():
            flash("That category already exists.", "error")
        else:
            db.session.add(Category(name=name))
            db.session.commit()
            flash("Category added.", "success")
        return redirect(url_for("admin_categories"))
    return render_template("admin/categories.html", categories=Category.query.order_by(Category.name).all())

@app.route("/owner-categories/<int:category_id>/delete", methods=["POST"])
@admin_required
def delete_category(category_id):
    category = db.get_or_404(Category, category_id)
    if Product.query.filter_by(category=category.name).first():
        flash("Move the category’s products to another aisle before deleting it.", "error")
    else:
        db.session.delete(category)
        db.session.commit()
        flash("Category removed.", "success")
    return redirect(url_for("admin_categories"))

@app.route("/owner-orders/<int:order_id>/status", methods=["POST"])
@admin_required
def update_order_status(order_id):
    order = db.get_or_404(Order, order_id)
    status = request.form.get("status", "")
    if status not in ORDER_STATUSES:
        flash("Choose a valid order status.", "error")
    elif order.status == "Cancelled" and status != "Cancelled":
        flash("Cancelled orders cannot be reopened.", "error")
    elif status == "Cancelled" and order.status in ("Out for delivery", "Delivered"):
        flash("An order already out for delivery or delivered cannot be cancelled.", "error")
    elif status != "Cancelled" and ORDER_PROGRESS.get(status, -1) < ORDER_PROGRESS.get(order.status, -1):
        flash("Order statuses cannot move backwards.", "error")
    else:
        if status == "Cancelled" and order.status != "Cancelled":
            restore_order_inventory(order)
        order.status = status
        db.session.commit()
        flash(f"{format_order_number(order)} updated to {status}.", "success")
    return redirect(url_for(
        "admin_orders",
        q=request.form.get("q", ""),
        status=request.form.get("filter_status", ""),
    ))

@app.route("/owner-logout", methods=["POST"])
@admin_required
def admin_logout():
    session.pop("admin_id", None)
    return redirect(url_for("owner_login"))

@app.cli.command("init-db")
def init_db():
    db.create_all()
    ensure_schema()
    if Category.query.count() == 0:
        db.session.add_all(Category(name=name) for name in CATEGORIES)
    password = os.getenv("ADMIN_PASSWORD", "")
    admin = Admin.query.first()
    username = os.getenv("ADMIN_USERNAME") or (admin.username if admin else "owner")
    if password and len(password) < 12:
        raise ClickException("ADMIN_PASSWORD must be at least 12 characters.")
    if admin and password:
        admin.username = username
        admin.password_hash = generate_password_hash(password)
    elif admin and check_password_hash(admin.password_hash, LEGACY_ADMIN_PASSWORD):
        raise ClickException("A legacy default admin password was found. Set ADMIN_PASSWORD and rerun init-db to secure the account.")
    elif not admin:
        if not password:
            raise ClickException("Set ADMIN_PASSWORD to a unique password of at least 12 characters before initializing the database.")
        db.session.add(Admin(username=username, password_hash=generate_password_hash(password)))
    if Product.query.count() == 0:
        demo = [
            ("Farm Fresh Tomatoes", "Fruits & Vegetables", "Fresh, ripe tomatoes for everyday cooking.", 35, 40, "https://images.unsplash.com/photo-1546094096-0df4bcaaa337?auto=format&fit=crop&w=700&q=85", True),
            ("Premium Basmati Rice 1kg", "Rice & Grains", "Aromatic long-grain rice for special meals.", 120, 25, "https://images.unsplash.com/photo-1586201375761-83865001e31c?auto=format&fit=crop&w=700&q=85", True),
            ("Fresh Milk 1L", "Dairy Products", "Daily fresh milk for tea, coffee and breakfast.", 55, 30, "https://images.unsplash.com/photo-1563636619-e9143da7973b?auto=format&fit=crop&w=700&q=85", True),
            ("Seasonal Sweet Mangoes", "Fruits & Vegetables", "Juicy seasonal mangoes, carefully selected.", 90, 20, "https://images.unsplash.com/photo-1553279768-865429fa0078?auto=format&fit=crop&w=700&q=85", True),
            ("Classic Potato Chips", "Snacks & Biscuits", "Crispy, savoury chips for snack time.", 20, 50, "https://images.unsplash.com/photo-1566478989037-eec170784d0b?auto=format&fit=crop&w=700&q=85", False),
            ("Sunflower Oil 1L", "Cooking Essentials", "A versatile everyday cooking essential.", 145, 15, "https://images.unsplash.com/photo-1474979266404-7eaacbcd87c5?auto=format&fit=crop&w=700&q=85", False),
            ("Fresh Green Broccoli", "Fruits & Vegetables", "A crisp, nutrient-rich addition to your meals.", 75, 18, "https://images.unsplash.com/photo-1584270354949-c26b0d5b4a0c?auto=format&fit=crop&w=700&q=85", False),
            ("Orange Juice 1L", "Beverages", "Bright, fruity refreshment for the whole family.", 99, 22, "https://images.unsplash.com/photo-1600271886742-f049cd451bba?auto=format&fit=crop&w=700&q=85", False),
            ("Country Wheat Bread", "Bakery Products", "Soft, freshly baked bread for breakfast and snacks.", 45, 16, "https://images.unsplash.com/photo-1509440159596-0249088772ff?auto=format&fit=crop&w=700&q=85", False),
            ("Gentle Hand Wash", "Personal Care", "A gentle everyday hand wash for the family.", 89, 14, "https://images.unsplash.com/photo-1608248543803-ba4f8c70ae0b?auto=format&fit=crop&w=700&q=85", False),
        ]
        for name, cat, desc, price, stock, img, featured in demo:
            unit = "litre" if any(word in name.lower() for word in ("milk", "litre", "oil", "juice")) else ("kg" if cat in ("Fruits & Vegetables", "Rice & Grains") else "piece")
            db.session.add(Product(name=name, category=cat, description=desc, price=price,
                                   stock=stock, image_url=img, featured=featured, discount_percent=0, unit=unit))
    db.session.commit()
    ensure_schema()
    print(f"Database initialized. Admin username: {username}. Keep your configured password private.")

def ensure_schema():
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "customer_account" in tables:
        customer_columns = {column["name"] for column in inspector.get_columns("customer_account")}
        if "password_reset_nonce" not in customer_columns:
            db.session.execute(text(
                "ALTER TABLE customer_account ADD COLUMN password_reset_nonce VARCHAR(64)"
            ))
            db.session.commit()
    if "order" in tables:
        order_columns = {column["name"] for column in inspector.get_columns("order")}
        if "customer_id" not in order_columns:
            db.session.execute(text(
                "ALTER TABLE \"order\" ADD COLUMN customer_id INTEGER REFERENCES customer_account(id)"
            ))
            db.session.commit()
        db.session.execute(text(
            'CREATE INDEX IF NOT EXISTS ix_order_customer_id ON "order" (customer_id)'
        ))
        db.session.execute(text(
            'UPDATE "order" SET status = \'Confirmed\' WHERE lower(status) = \'processing\''
        ))
    if "product" in tables:
        columns = {column["name"] for column in inspector.get_columns("product")}
        if "discount_percent" not in columns:
            db.session.execute(text("ALTER TABLE product ADD COLUMN discount_percent INTEGER NOT NULL DEFAULT 0"))
            db.session.commit()
        if "unit" not in columns:
            db.session.execute(text("ALTER TABLE product ADD COLUMN unit VARCHAR(20) NOT NULL DEFAULT 'piece'"))
            db.session.commit()
        for old, new in {
            "Fruits": "Fruits & Vegetables",
            "Vegetables": "Fruits & Vegetables",
            "Groceries": "Rice & Grains",
            "Dairy": "Dairy Products",
            "Snacks": "Snacks & Biscuits",
            "Oil & Masala": "Cooking Essentials",
        }.items():
            db.session.execute(
                text("UPDATE product SET category = :new WHERE category = :old"),
                {"old": old, "new": new},
            )
        db.session.execute(text("""
            UPDATE product
            SET unit = 'kg'
            WHERE unit = 'piece'
              AND category IN ('Fruits & Vegetables', 'Rice & Grains')
        """))
        db.session.execute(text("""
            UPDATE product
            SET unit = 'litre'
            WHERE unit = 'piece'
              AND (
                    lower(name) LIKE '%milk%'
                    OR lower(name) LIKE '%litre%'
                    OR lower(name) LIKE '%oil%'
                    OR lower(name) LIKE '%juice%'
                  )
        """))
        db.session.commit()

    if "customer" in tables:
        legacy_columns = {column["name"] for column in inspector.get_columns("customer")}
        required = {"google_sub", "email", "name"}
        if required.issubset(legacy_columns):
            id_column = "id, " if "id" in legacy_columns else ""
            created_column = ", created_at" if "created_at" in legacy_columns else ""
            selected_created_column = ", created_at" if created_column else ""
            legacy_customers = db.session.execute(text(
                f"SELECT {id_column}google_sub, email, name{selected_created_column} FROM customer"
            )).mappings()
            for legacy in legacy_customers:
                google_sub = legacy["google_sub"]
                email = (legacy["email"] or "").strip().lower() or None
                identity_filters = []
                if google_sub:
                    identity_filters.append(Customer.google_sub == google_sub)
                if email:
                    identity_filters.append(Customer.email == email)
                customer = Customer.query.filter(db.or_(*identity_filters)).first() if identity_filters else None
                if customer:
                    if google_sub and not customer.google_sub:
                        customer.google_sub = google_sub
                    continue
                created_at = legacy["created_at"] if created_column else datetime.utcnow()
                if isinstance(created_at, str):
                    try:
                        created_at = datetime.fromisoformat(created_at)
                    except ValueError:
                        created_at = datetime.utcnow()
                legacy_id = legacy["id"] if id_column else None
                if legacy_id and db.session.get(Customer, legacy_id):
                    legacy_id = None
                db.session.add(Customer(
                    id=legacy_id,
                    google_sub=google_sub, email=email,
                    name=(legacy["name"] or "SAARA customer")[:120],
                    created_at=created_at or datetime.utcnow(),
                ))
            db.session.commit()

    for product in Product.query.all():
        if product.variants:
            continue
        raw_unit = (product.unit or "piece").strip().lower()
        unit = {
            "piece": "pcs", "pieces": "pcs", "litre": "L", "liter": "L",
            "l": "L", "kg": "kg", "g": "g", "ml": "ml",
        }.get(raw_unit, "pcs")
        product.variants.append(ProductVariant(
            label=f"1 {unit}", amount=1, unit=unit,
            price=product.price, stock=product.stock,
            discount_percent=product.discount_percent, enabled=True,
        ))
    db.session.commit()

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        ensure_schema()
    app.run(debug=False)
