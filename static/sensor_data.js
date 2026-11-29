async function loadSensorData() {

    try {

        const response = await fetch("/api/firebase/history");
        const data = await response.json();

        if (!data.success) {
            console.error("Firebase error:", data.message);
            return;
        }

        const readings = [...data.readings].reverse();

        const tableBody = document.getElementById("sensorTableBody");

        if (readings.length === 0) {

            tableBody.innerHTML = `
                <tr>
                    <td colspan="10">
                        No sensor readings available.
                    </td>
                </tr>
            `;

            return;
        }

        tableBody.innerHTML = readings.map(reading => {

            return `
                <tr>
                    <td>${reading.reading_id ?? "-"}</td>
                    <td>${reading.timestamp ?? "-"}</td>
                    <td>${reading.soil_moisture ?? "-"}%</td>
                    <td>${reading.temperature ?? "-"}°C</td>
                    <td>${reading.humidity ?? "-"}%</td>
                    <td>${reading.rain ? "Yes" : "No"}</td>
                    <td>${reading.light ?? "-"}%</td>
                    <td>${reading.pump ? "ON" : "OFF"}</td>
                    <td>${reading.mode ?? "-"}</td>
                    <td>${reading.soil_status ?? "-"}</td>
                </tr>
            `;

        }).join("");

    } catch (error) {

        console.error("Failed to load sensor data:", error);

    }
}


loadSensorData();

setInterval(loadSensorData, 5000);