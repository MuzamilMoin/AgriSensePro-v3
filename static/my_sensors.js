// The customer's own soil sensor readings.
(() => {

    const api = document.body.dataset.api;
    const rows = document.getElementById("readingRows");

    function cell(text) {
        const element = document.createElement("td");
        element.textContent = text;
        return element;
    }

    async function load() {
        try {
            const response = await fetch(`${api}/readings`, { cache: "no-store" });

            if (response.status === 401) {
                window.location.href = "/login";
                return;
            }
            if (!response.ok) throw new Error(`HTTP ${response.status}`);

            const readings = await response.json();

            if (!readings.length) {
                const empty = cell("No readings yet. Connect your device.");
                empty.colSpan = 12;
                const row = document.createElement("tr");
                row.appendChild(empty);
                rows.replaceChildren(row);
                return;
            }

            rows.replaceChildren(...readings.map((item) => {
                const row = document.createElement("tr");
                row.append(...[
                    item.time,
                    `${item.soil_moisture1}%`,
                    `${item.soil_moisture2}%`,
                    `${item.soil_moisture3}%`,
                    `${item.soil_moisture4}%`,
                    `${item.average_soil_moisture}%`,
                    item.soil_status,
                    `${item.temperature}°C`,
                    `${item.humidity}%`,
                    `${item.light}%`,
                    item.rain ? "Yes" : "No",
                    item.pump ? "ON" : "OFF"
                ].map(cell));
                return row;
            }));

        } catch (error) {
            console.error("Failed to load readings:", error);
        }
    }

    load();
    setInterval(load, 5000);

})();
