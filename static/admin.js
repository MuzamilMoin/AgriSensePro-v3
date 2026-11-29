// Admin panel: mode, pump and pump settings.
// Wrapped so its names do not clash with camera.js on the same page.
(() => {

    const csrf =
        document.querySelector('meta[name="csrf-token"]').content;

    const element = (id) => document.getElementById(id);


    async function send(url, body, messageElement) {

        messageElement.textContent = "";

        try {
            const response = await fetch(url, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": csrf
                },
                body: JSON.stringify(body)
            });

            if (response.status === 401) {
                window.location.href = "/login";
                return;
            }

            const result = await response.json();

            if (result.message) {
                messageElement.textContent = result.message;
            }

            await refresh();

        } catch (error) {
            console.error(error);
            messageElement.textContent = "Could not reach the server.";
        }
    }


    async function refresh() {

        try {
            const response = await fetch("/api/sensors", {
                cache: "no-store"
            });

            if (!response.ok) return;

            const data = await response.json();
            const manual = data.mode === "manual";

            element("modeBadge").textContent = data.mode.toUpperCase();
            element("automaticButton").classList.toggle("active", !manual);
            element("manualButton").classList.toggle("active", manual);

            element("statusPump").textContent = data.pump ? "ON" : "OFF";
            element("statusSoil").textContent =
                `${Number(data.average_soil_moisture).toFixed(1)}% (${data.soil_status})`;
            element("statusClimate").textContent =
                `${Number(data.temperature).toFixed(1)}°C / ${Math.round(data.humidity)}%`;
            element("statusRain").textContent = data.rain ? "YES" : "NO";
            element("statusUpdated").textContent = data.last_updated;

        } catch (error) {
            console.error("Failed to refresh status:", error);
        }
    }


    const control = element("controlMessage");

    element("automaticButton").addEventListener("click",
        () => send("/api/mode", { mode: "automatic" }, control));

    element("manualButton").addEventListener("click",
        () => send("/api/mode", { mode: "manual" }, control));

    element("pumpOnButton").addEventListener("click",
        () => send("/api/pump", { action: "on" }, control));

    element("pumpOffButton").addEventListener("click",
        () => send("/api/pump", { action: "off" }, control));

    element("settingsForm").addEventListener("submit", (event) => {
        event.preventDefault();

        send("/api/admin/settings", {
            pump_on_below: element("pumpOnBelow").value,
            pump_off_at: element("pumpOffAt").value
        }, element("settingsMessage"));
    });

    refresh();
    setInterval(refresh, 2000);

})();
