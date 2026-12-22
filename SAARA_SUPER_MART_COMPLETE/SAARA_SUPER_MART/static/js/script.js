document.addEventListener("DOMContentLoaded", () => {
  document.body.classList.add("page-ready");
  const revealItems = document.querySelectorAll(".product-card, .section-block, .promo-banner, .review-section, .store-cta, .customer-order-card, .tracking-timeline");
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver((entries, currentObserver) => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          currentObserver.unobserve(entry.target);
        }
      });
    }, { threshold: 0.08 });
    revealItems.forEach(item => {
      item.classList.add("will-reveal");
      observer.observe(item);
    });
  }

  document.querySelectorAll('input[type="number"][max]').forEach(input => {
    input.addEventListener("change", () => {
      const max = Number(input.max);
      if (Number.isFinite(max) && Number(input.value) > max) input.value = String(max);
      input.classList.add("quantity-changed");
      window.setTimeout(() => input.classList.remove("quantity-changed"), 240);
    });
  });

  const variantSelect = document.querySelector("#variant-select");
  if (variantSelect) {
    const price = document.querySelector("#variant-price");
    const regular = document.querySelector("#variant-regular");
    const unit = document.querySelector("#variant-unit");
    const discount = document.querySelector("#variant-discount");
    const discountBadge = document.querySelector("#variant-discount-badge");
    const stock = document.querySelector("#variant-stock");
    const quantity = document.querySelector("#qty");
    const buttons = document.querySelectorAll(".detail-buy button[type='submit']");
    const updateVariant = () => {
      const option = variantSelect.selectedOptions[0];
      if (!option) return;
      const count = Number(option.dataset.stock || 0);
      const salePrice = Number(option.dataset.price || 0);
      const regularPrice = Number(option.dataset.regular || 0);
      const discountPercent = Number(option.dataset.discount || 0);
      price.textContent = `₹${salePrice.toFixed(2)}`;
      unit.textContent = `/ ${option.dataset.label}`;
      regular.hidden = discountPercent <= 0;
      regular.textContent = discountPercent > 0 ? `₹${regularPrice.toFixed(2)}` : "";
      discount.textContent = discountPercent > 0 ? `Save ${discountPercent}%` : "";
      discountBadge.hidden = discountPercent <= 0;
      discountBadge.textContent = discountPercent > 0 ? `${discountPercent}% off` : "";
      stock.textContent = count > 0 ? `${count} available` : "Currently unavailable";
      stock.classList.toggle("out-stock", count <= 0);
      quantity.max = String(count);
      if (Number(quantity.value) > count) quantity.value = String(count || 1);
      buttons.forEach(button => { button.disabled = count <= 0; });
    };
    variantSelect.addEventListener("change", updateVariant);
  }

  const savedAddressSelect = document.querySelector("#saved-address-select");
  if (savedAddressSelect) {
    const checkoutForm = savedAddressSelect.closest("form");
    const nameInput = checkoutForm.querySelector('input[name="name"]');
    const phoneInput = checkoutForm.querySelector('input[name="phone"]');
    const addressInput = checkoutForm.querySelector('textarea[name="address"]');
    savedAddressSelect.addEventListener("change", () => {
      const option = savedAddressSelect.selectedOptions[0];
      if (!option.value) return;
      nameInput.value = option.dataset.name;
      phoneInput.value = option.dataset.phone;
      addressInput.value = option.dataset.address;
    });
    [nameInput, phoneInput, addressInput].forEach(input => {
      input.addEventListener("input", () => {
        if (savedAddressSelect.value) savedAddressSelect.value = "";
      });
    });
  }

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const offerCountdown = document.querySelector("[data-offer-countdown]");
  if (offerCountdown) {
    const deadline = Number(offerCountdown.dataset.deadline);
    const updateCountdown = () => {
      const remaining = deadline - Date.now();
      if (!Number.isFinite(deadline) || remaining <= 0) {
        offerCountdown.hidden = true;
        return false;
      }
      const seconds = Math.floor(remaining / 1000);
      const values = {
        days: Math.floor(seconds / 86400),
        hours: Math.floor((seconds % 86400) / 3600),
        minutes: Math.floor((seconds % 3600) / 60),
        seconds: seconds % 60
      };
      Object.keys(values).forEach(unit => {
        offerCountdown.querySelector(`[data-countdown-${unit}]`).textContent =
          String(values[unit]).padStart(2, "0");
      });
      return true;
    };
    if (updateCountdown()) {
      const countdownInterval = window.setInterval(() => {
        if (!updateCountdown()) window.clearInterval(countdownInterval);
      }, 1000);
    }
  }

  document.querySelectorAll("form[data-cart-add]").forEach(form => {
    form.addEventListener("submit", event => {
      if (form.dataset.submitting === "true") return;
      event.preventDefault();
      form.dataset.submitting = "true";
      const submitter = event.submitter;
      if (submitter && submitter.name === "next") {
        let nextInput = form.querySelector('input[type="hidden"][name="next"]');
        if (!nextInput) {
          nextInput = document.createElement("input");
          nextInput.type = "hidden";
          nextInput.name = "next";
          form.appendChild(nextInput);
        }
        nextInput.value = submitter.value;
      }
      const cart = document.querySelector(".cart-action");
      const sourceImage = form.closest(".product-card")?.querySelector(".product-image-wrap img")
        || document.querySelector(".detail-photo img");
      if (!reducedMotion && cart && sourceImage) {
        const from = sourceImage.getBoundingClientRect();
        const to = cart.getBoundingClientRect();
        const flyer = sourceImage.cloneNode();
        flyer.className = "cart-flyer";
        flyer.setAttribute("aria-hidden", "true");
        flyer.style.left = `${from.left}px`;
        flyer.style.top = `${from.top}px`;
        flyer.style.width = `${Math.min(from.width, 90)}px`;
        flyer.style.height = `${Math.min(from.height, 90)}px`;
        document.body.appendChild(flyer);
        if (typeof flyer.animate === "function") {
          flyer.animate([
            { transform: "translate(0,0) scale(1)", opacity: 1 },
            { transform: `translate(${to.left - from.left}px,${to.top - from.top}px) scale(.12)`, opacity: .25 }
          ], { duration: 380, easing: "cubic-bezier(.2,.7,.25,1)" }).onfinish = () => flyer.remove();
        } else {
          flyer.remove();
        }
        cart.classList.add("cart-bounce");
        window.setTimeout(() => cart.classList.remove("cart-bounce"), 420);
      }
      window.setTimeout(() => form.submit(), reducedMotion ? 0 : 400);
    });
  });
});
