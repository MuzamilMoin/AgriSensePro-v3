// A customer's dashboard. The admin sees the same page for any customer.
(() => {

    const api = document.getElementById("customerPage").dataset.api;
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    const element = (id) => document.getElementById(id);


    async function get(path) {
        const response = await fetch(`${api}/${path}`, { cache: "no-store" });

        if (response.status === 401) {
            window.location.href = "/login";
        }
        if (!response.ok) throw new Error(`HTTP ${response.status}`);

        return response.json();
    }


    async function send(path, body, messageElement) {
        messageElement.textContent = "";

        try {
            const response = await fetch(`${api}/${path}`, {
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
            messageElement.textContent = result.message || "";
            await refresh();

        } catch (error) {
            console.error(error);
            messageElement.textContent = "Could not reach the server.";
        }
    }


    async function refresh() {
        try {
            const data = await get("state");
            const manual = data.mode === "manual";
            const reading = data.latest;

            // The control buttons exist only on the customer's own page.
            if (element("modeBadge")) {
                element("modeBadge").textContent = data.mode.toUpperCase();
                element("automaticButton").classList.toggle("active", !manual);
                element("manualButton").classList.toggle("active", manual);
            }

            element("pumpState").textContent = data.pump ? "ON" : "OFF";

            if (!reading) return;

            element("readingTime").textContent = reading.time;
            element("soil").textContent =
                `${reading.average_soil_moisture.toFixed(1)}% (${reading.soil_status})`;
            element("sensors").textContent = [1, 2, 3, 4]
                .map((i) => `${Math.round(reading[`soil_moisture${i}`])}%`)
                .join(" / ");
            element("temperature").textContent = `${reading.temperature.toFixed(1)}°C`;
            element("humidity").textContent = `${Math.round(reading.humidity)}%`;
            element("light").textContent = `${Math.round(reading.light)}%`;
            element("rain").textContent = reading.rain ? "YES" : "NO";

        } catch (error) {
            console.error("Failed to refresh:", error);
        }
    }


    async function refreshHistory() {
        try {
            const rows = await get("readings");

            element("historyRows").replaceChildren(...rows.map((item) => {
                const row = document.createElement("tr");

                [
                    item.time,
                    item.average_soil_moisture,
                    item.temperature,
                    item.humidity,
                    item.rain ? "Yes" : "No",
                    item.pump ? "ON" : "OFF",
                    item.mode
                ].forEach((value) => {
                    const cell = document.createElement("td");
                    cell.textContent = value;
                    row.appendChild(cell);
                });

                return row;
            }));

        } catch (error) {
            console.error("Failed to load history:", error);
        }
    }


    function setUpControls() {
        const control = element("controlMessage");

        element("automaticButton").addEventListener("click",
            () => send("mode", { mode: "automatic" }, control));
        element("manualButton").addEventListener("click",
            () => send("mode", { mode: "manual" }, control));
        element("pumpOnButton").addEventListener("click",
            () => send("pump", { action: "on" }, control));
        element("pumpOffButton").addEventListener("click",
            () => send("pump", { action: "off" }, control));

        // The % threshold form was removed: the pump only has ON/OFF buttons.
        const settings = element("settingsForm");
        if (settings) settings.addEventListener("submit", (event) => {
            event.preventDefault();
            send("levels", {
                pump_on_below: element("pumpOnBelow").value,
                pump_off_at: element("pumpOffAt").value
            }, element("settingsMessage"));
        });
    }


    if (element("controlMessage")) setUpControls();

    refresh();
    refreshHistory();
    setInterval(refresh, 3000);
    // Slower, because each refresh reads 20 records from Firebase.
    setInterval(refreshHistory, 60000);

})();
