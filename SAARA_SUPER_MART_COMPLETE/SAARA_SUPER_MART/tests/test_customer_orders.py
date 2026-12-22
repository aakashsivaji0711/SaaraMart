import os
import re
import unittest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

import app as store


class CustomerOrderTests(unittest.TestCase):
    def setUp(self):
        store.app.config.update(TESTING=True)
        with store.app.app_context():
            store.db.drop_all()
            store.db.create_all()
            store.ensure_schema()
            store.db.session.add(store.Category(name="Rice & Grains"))
            self.product = store.Product(
                name="Basmati Rice", category="Rice & Grains",
                description="Rice", price=65, stock=8, unit="kg",
            )
            self.product.variants.extend([
                store.ProductVariant(label="500 g", amount=500, unit="g", price=35, stock=5),
                store.ProductVariant(label="1 kg", amount=1, unit="kg", price=65, stock=3),
            ])
            store.db.session.add(self.product)
            store.db.session.commit()
            self.product_id = self.product.id
            self.variant_id = self.product.variants[0].id
        self.client = store.app.test_client()

    def csrf_token(self, path="/"):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
        self.assertIsNotNone(match)
        return match.group(1).decode()

    def register_customer(self, phone="8675743929", email="shopper@example.test"):
        csrf = self.csrf_token("/register")
        response = self.client.post("/register", data={
            "csrf_token": csrf, "name": "Shopper", "phone": phone,
            "email": email, "password": "StrongPassword123",
            "confirm_password": "StrongPassword123",
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as customer_session:
            return customer_session["customer_id"]

    def test_customer_can_sign_in_by_mobile_or_email(self):
        customer_id = self.register_customer()
        csrf = self.csrf_token("/account")
        self.client.post("/account/logout", data={"csrf_token": csrf})
        csrf = self.csrf_token("/sign-in")
        response = self.client.post("/login", data={
            "csrf_token": csrf, "identifier": "8675743929",
            "password": "StrongPassword123",
        })
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as customer_session:
            self.assertEqual(customer_session["customer_id"], customer_id)
        csrf = self.csrf_token("/account")
        self.client.post("/account/logout", data={"csrf_token": csrf})
        csrf = self.csrf_token("/sign-in")
        response = self.client.post("/login", data={
            "csrf_token": csrf, "identifier": "shopper@example.test",
            "password": "StrongPassword123",
        })
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as customer_session:
            self.assertEqual(customer_session["customer_id"], customer_id)

    def test_variant_checkout_stores_exact_price_and_reduces_selected_stock(self):
        customer_id = self.register_customer()
        with store.app.app_context():
            customer = store.db.session.get(store.Customer, customer_id)
            self.assertTrue(store.check_password_hash(customer.password_hash, "StrongPassword123"))
            self.assertNotEqual(customer.password_hash, "StrongPassword123")
        csrf = self.csrf_token(f"/product/{self.product_id}")
        self.client.post(f"/cart/add/{self.product_id}", data={
            "csrf_token": csrf, "variant_id": self.variant_id, "qty": "2",
        })
        cart = self.client.get("/cart")
        self.assertIn(b"70.00", cart.data)
        csrf = re.search(rb'name="csrf_token" value="([^"]+)"', cart.data).group(1).decode()
        response = self.client.post("/checkout", data={
            "csrf_token": csrf, "name": "Shopper", "phone": "8675743929",
            "address": "12 Market Street", "payment_method": "COD",
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"has been placed", response.data)
        with store.app.app_context():
            order = store.Order.query.one()
            line = order.order_lines[0]
            self.assertEqual(order.customer_id, customer_id)
            self.assertEqual(line.variant_id, self.variant_id)
            self.assertEqual(line.variant_label, "500 g")
            self.assertEqual(line.quantity, 2)
            self.assertEqual(line.unit_price, 35)
            self.assertEqual(store.db.session.get(store.ProductVariant, self.variant_id).stock, 3)
            order_id = order.id
        detail = self.client.get(f"/account/orders/{order_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn(b"500 g", detail.data)
        self.assertEqual(self.client.get(f"/account/orders/{order_id}/invoice").status_code, 200)
        csrf = re.search(rb'name="csrf_token" value="([^"]+)"', detail.data).group(1).decode()
        cancelled = self.client.post(
            f"/account/orders/{order_id}/cancel",
            data={"csrf_token": csrf},
            follow_redirects=True,
        )
        self.assertEqual(cancelled.status_code, 200)
        self.assertIn(b"This order was cancelled", cancelled.data)
        with store.app.app_context():
            self.assertEqual(store.db.session.get(store.ProductVariant, self.variant_id).stock, 5)

    def test_admin_can_create_update_disable_and_delete_variant(self):
        with self.client.session_transaction() as admin_session:
            admin_session["admin_id"] = 1
        csrf = self.csrf_token("/owner-products")
        response = self.client.post(f"/owner-products/{self.product_id}/variants", data={
            "csrf_token": csrf, "label": "5 kg", "amount": "5", "unit": "kg",
            "price": "320", "stock": "4", "discount_percent": "0",
        })
        self.assertEqual(response.status_code, 302)
        with store.app.app_context():
            variant = store.ProductVariant.query.filter_by(label="5 kg").one()
            variant_id = variant.id
        self.client.post(f"/owner-products/{self.product_id}/variants/{variant_id}/update", data={
            "csrf_token": csrf, "label": "5 kg", "amount": "5", "unit": "kg",
            "price": "300", "stock": "2", "discount_percent": "5", "enabled": "on",
        })
        with store.app.app_context():
            variant = store.db.session.get(store.ProductVariant, variant_id)
            self.assertEqual(variant.price, 300)
            self.assertEqual(variant.stock, 2)
            self.assertTrue(variant.enabled)
        deleted = self.client.post(
            f"/owner-products/{self.product_id}/variants/{variant_id}/delete",
            data={"csrf_token": csrf},
        )
        self.assertEqual(deleted.status_code, 302)
        with store.app.app_context():
            self.assertIsNone(store.db.session.get(store.ProductVariant, variant_id))

    def test_checkout_requires_login_and_preserves_guest_cart(self):
        csrf = self.csrf_token(f"/product/{self.product_id}")
        self.client.post(f"/cart/add/{self.product_id}", data={
            "csrf_token": csrf, "variant_id": self.variant_id, "qty": "1",
        })
        response = self.client.get("/checkout")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/sign-in", response.location)
        with self.client.session_transaction() as customer_session:
            self.assertEqual(customer_session["cart"], {str(self.variant_id): 1})
            self.assertEqual(customer_session["post_login_next"], "/checkout")

    def test_customer_can_checkout_with_own_saved_address(self):
        customer_id = self.register_customer()
        with store.app.app_context():
            customer = store.db.session.get(store.Customer, customer_id)
            saved = store.CustomerAddress(
                label="Home", recipient_name="Shopper",
                phone=customer.mobile_number, address="Erode saved address",
            )
            customer.addresses.append(saved)
            store.db.session.commit()
            address_id = saved.id
        csrf = self.csrf_token(f"/product/{self.product_id}")
        self.client.post(f"/cart/add/{self.product_id}", data={
            "csrf_token": csrf, "variant_id": self.variant_id, "qty": "1",
        })
        checkout_page = self.client.get("/checkout")
        self.assertIn(b"Use a saved address", checkout_page.data)
        csrf = re.search(rb'name="csrf_token" value="([^"]+)"', checkout_page.data).group(1).decode()
        response = self.client.post("/checkout", data={
            "csrf_token": csrf, "saved_address_id": str(address_id),
            "payment_method": "COD",
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        with store.app.app_context():
            order = store.Order.query.one()
            self.assertEqual(order.customer_id, customer_id)
            self.assertEqual(order.address, "Erode saved address")
            self.assertEqual(order.phone, "+918675743929")

    def test_upi_checkout_uses_configured_gpay_payee_without_claiming_payment(self):
        self.register_customer()
        csrf = self.csrf_token(f"/product/{self.product_id}")
        self.client.post(f"/cart/add/{self.product_id}", data={
            "csrf_token": csrf, "variant_id": self.variant_id, "qty": "1",
        })
        checkout_page = self.client.get("/checkout")
        csrf = re.search(rb'name="csrf_token" value="([^"]+)"', checkout_page.data).group(1).decode()
        previous_payee = store.SHOP_UPI_ID
        self.addCleanup(setattr, store, "SHOP_UPI_ID", previous_payee)
        store.SHOP_UPI_ID = "8675743929@ibl"
        response = self.client.post("/checkout", data={
            "csrf_token": csrf, "name": "Shopper", "phone": "8675743929",
            "address": "12 Market Street", "payment_method": "UPI",
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"pa=8675743929%40ibl", response.data)
        self.assertIn(b"Awaiting manual confirmation", response.data)
        with store.app.app_context():
            order = store.Order.query.one()
            self.assertEqual(order.payment_status, "Awaiting manual confirmation")

    def test_password_reset_link_is_time_limited_and_invalidated_after_use(self):
        with store.app.app_context():
            customer = store.Customer(
                name="Reset User", mobile_number="+918333333333",
                email="reset@example.test",
                password_hash=store.generate_password_hash("OldPassword123"),
                password_reset_nonce="one-time-reset-token",
            )
            store.db.session.add(customer)
            store.db.session.commit()
            token = store.reset_serializer().dumps({
                "email": customer.email,
                "nonce": customer.password_reset_nonce,
            })
        reset_page = self.client.get(f"/reset-password/{token}")
        self.assertEqual(reset_page.status_code, 200)
        csrf = re.search(rb'name="csrf_token" value="([^"]+)"', reset_page.data).group(1).decode()
        response = self.client.post(f"/reset-password/{token}", data={
            "csrf_token": csrf, "password": "NewSecurePassword123",
            "confirm_password": "NewSecurePassword123",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(f"/reset-password/{token}").status_code, 400)
        with store.app.app_context():
            customer = store.Customer.query.filter_by(email="reset@example.test").one()
            self.assertTrue(store.check_password_hash(customer.password_hash, "NewSecurePassword123"))

    def test_foreign_customer_cannot_view_invoice_or_tracking(self):
        with store.app.app_context():
            owner = store.Customer(name="Owner", mobile_number="+918111111111")
            other = store.Customer(name="Other", mobile_number="+918222222222")
            store.db.session.add_all([owner, other])
            store.db.session.flush()
            order = store.Order(
                customer_id=owner.id, customer_name="Owner", phone=owner.mobile_number,
                address="Owner address", items="Basmati Rice (500 g) × 1",
                total=65, payment_method="COD", status="Placed",
            )
            order.order_lines.append(store.OrderItem(
                product_id=self.product_id, variant_id=self.variant_id,
                product_name="Basmati Rice", product_image="",
                variant_label="500 g", quantity=1, unit_price=35, line_total=35,
            ))
            store.db.session.add(order)
            store.db.session.commit()
            order_id, other_id = order.id, other.id
        with self.client.session_transaction() as customer_session:
            customer_session["customer_id"] = other_id
            customer_session["_csrf_token"] = "test-csrf"
        self.assertEqual(self.client.get(f"/account/orders/{order_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/account/orders/{order_id}/invoice").status_code, 404)
        orders_page = self.client.get("/account/orders")
        self.assertEqual(orders_page.status_code, 200)
        self.assertNotIn(b"Owner address", orders_page.data)
        cancel = self.client.post(
            f"/account/orders/{order_id}/cancel",
            data={"csrf_token": "test-csrf"},
        )
        self.assertEqual(cancel.status_code, 404)
        with store.app.app_context():
            self.assertEqual(store.db.session.get(store.Order, order_id).status, "Placed")

    def test_existing_google_customers_migrate_without_losing_identity(self):
        with store.app.app_context():
            store.db.session.execute(store.text(
                "CREATE TABLE customer (id INTEGER PRIMARY KEY, google_sub VARCHAR(255) NOT NULL, "
                "email VARCHAR(255) NOT NULL, name VARCHAR(120) NOT NULL, created_at DATETIME NOT NULL)"
            ))
            store.db.session.execute(store.text(
                "INSERT INTO customer (id, google_sub, email, name, created_at) "
                "VALUES (42, 'legacy-sub', 'legacy@example.test', 'Legacy Customer', '2025-01-02 03:04:05')"
            ))
            store.db.session.commit()
            store.ensure_schema()
            migrated = store.Customer.query.filter_by(google_sub="legacy-sub").one()
            self.assertEqual(migrated.id, 42)
            self.assertEqual(migrated.email, "legacy@example.test")
            self.assertEqual(migrated.name, "Legacy Customer")
            store.db.session.execute(store.text("DROP TABLE customer"))
            store.db.session.commit()


if __name__ == "__main__":
    unittest.main()
