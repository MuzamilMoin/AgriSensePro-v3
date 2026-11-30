// Admin panel: live status only. Customers control their own irrigation.
(() => {

    const element = (id) => document.getElementById(id);


    async function refresh() {

        try {
            const response = await fetch("/api/sensors", {
                cache: "no-store"
            });

            if (!response.ok) return;

            const data = await response.json();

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


    refresh();
    setInterval(refresh, 2000);

})();
