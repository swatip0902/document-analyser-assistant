/* ==========================================================================
   Document Intelligence Assistant — Shared Frontend JavaScript Utilities
   ========================================================================== */

document.addEventListener("DOMContentLoaded", () => {
    // 1. Toggle password visibility on auth/profile forms
    document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const targetId = btn.getAttribute("data-toggle-password");
            const input = document.getElementById(targetId);
            const icon = btn.querySelector("i");
            if (!input) return;

            const isPassword = input.type === "password";
            input.type = isPassword ? "text" : "password";
            if (icon) {
                icon.classList.toggle("bi-eye", !isPassword);
                icon.classList.toggle("bi-eye-slash", isPassword);
            }
        });
    });

    // 2. Show inline spinner on forms marked with [data-loading-form]
    document.querySelectorAll("form[data-loading-form]").forEach((form) => {
        form.addEventListener("submit", () => {
            if (!form.checkValidity()) return;
            const submitBtn = form.querySelector("button[type='submit']");
            const overlayMsg = form.getAttribute("data-loading-overlay");

            if (submitBtn) {
                const label = submitBtn.getAttribute("data-loading-text") || "Processing...";
                submitBtn.disabled = true;
                submitBtn.innerHTML =
                    `<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>${label}`;
            }
            if (overlayMsg) {
                showLoader(overlayMsg);
            }
        });
    });

    // 3. Auto-dismiss non-danger flash messages after 5 seconds
    document.querySelectorAll(".alert.auto-dismiss").forEach((alertEl) => {
        setTimeout(() => {
            if (window.bootstrap && bootstrap.Alert) {
                const bsAlert = bootstrap.Alert.getOrCreateInstance(alertEl);
                bsAlert.close();
            }
        }, 5000);
    });
});

/**
 * Show the global AI processing overlay.
 */
function showLoader(message = "Processing with AI...") {
    const overlay = document.getElementById("globalLoader");
    const msgEl = document.getElementById("globalLoaderText");
    if (msgEl) msgEl.textContent = message;
    if (overlay) overlay.classList.add("show");
}

/**
 * Hide the global AI processing overlay.
 */
function hideLoader() {
    const overlay = document.getElementById("globalLoader");
    if (overlay) overlay.classList.remove("show");
}

/**
 * Escape HTML before injecting user or AI text into innerHTML (prevents XSS).
 */
function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
}
