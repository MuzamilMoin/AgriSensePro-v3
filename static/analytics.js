let environmentChart = null;
let soilChart = null;


// ============================================================
// CHART SETUP
// ============================================================

function createCharts() {

    const environmentCanvas =
        document.getElementById("environmentChart");

    const soilCanvas =
        document.getElementById("soilChart");


    environmentChart = new Chart(environmentCanvas, {

        type: "line",

        data: {
            labels: [],
            datasets: [
                {
                    label: "Temperature (°C)",
                    data: [],
                    tension: 0.4,
                    fill: false
                },
                {
                    label: "Humidity (%)",
                    data: [],
                    tension: 0.4,
                    fill: false
                }
            ]
        },

        options: {
            responsive: true,
            maintainAspectRatio: false,

            interaction: {
                intersect: false,
                mode: "index"
            },

            plugins: {
                legend: {
                    display: true
                }
            },

            scales: {
                y: {
                    beginAtZero: false
                }
            }
        }
    });


    soilChart = new Chart(soilCanvas, {

        type: "line",

        data: {
            labels: [],
            datasets: [
                {
                    label: "Soil Moisture (%)",
                    data: [],
                    tension: 0.4,
                    fill: true
                }
            ]
        },

        options: {
            responsive: true,
            maintainAspectRatio: false,

            interaction: {
                intersect: false,
                mode: "index"
            },

            plugins: {
                legend: {
                    display: false
                }
            },

            scales: {
                y: {
                    min: 0,
                    max: 100
                }
            }
        }
    });
}


// ============================================================
// UPDATE SENSOR CARDS
// ============================================================

function updateSensorCards(data) {

    const soil = Number(data.soil_moisture || 0);
    const temperature = Number(data.temperature || 0);
    const humidity = Number(data.humidity || 0);
    const light = Number(data.light || 0);

    const rain = data.rain;
    const pump = data.pump;
    const mode = data.mode;


    // Soil

    document.getElementById("analyticsSoil").textContent =
        Math.round(soil);

    document.getElementById("analyticsSoilProgress").style.width =
        `${soil}%`;

    document.getElementById("analyticsSoilStatus").textContent =
        data.soil_status || "--";


    // Temperature

    document.getElementById("analyticsTemperature").textContent =
        temperature.toFixed(1);

    let temperatureStatus = "Normal";

    if (temperature < 18) {
        temperatureStatus = "Cool";
    } else if (temperature > 35) {
        temperatureStatus = "High";
    }

    document.getElementById(
        "analyticsTemperatureStatus"
    ).textContent = temperatureStatus;


    // Humidity

    document.getElementById("analyticsHumidity").textContent =
        Math.round(humidity);

    document.getElementById(
        "analyticsHumidityProgress"
    ).style.width = `${humidity}%`;


    // Light

    document.getElementById("analyticsLight").textContent =
        Math.round(light);

    document.getElementById(
        "analyticsLightProgress"
    ).style.width = `${light}%`;


    let lightStatus = "Low";

    if (light >= 70) {
        lightStatus = "Bright";
    } else if (light >= 35) {
        lightStatus = "Moderate";
    }

    document.getElementById(
        "analyticsLightStatus"
    ).textContent = lightStatus;


    // Rain

    const rainDetected =
        rain === true ||
        rain === "yes" ||
        rain === "rain" ||
        rain === "detected";

    const rainState =
        document.getElementById("analyticsRainState");

    const rainDescription =
        document.getElementById("analyticsRainDescription");

    const rainIrrigation =
        document.getElementById("analyticsRainIrrigation");


    if (rainDetected) {

        rainState.textContent = "RAIN DETECTED";

        rainDescription.textContent =
            "Natural rainfall detected";

        rainIrrigation.textContent =
            "Pump disabled";

    } else {

        rainState.textContent = "NO RAIN";

        rainDescription.textContent =
            "No rainfall detected";

        rainIrrigation.textContent =
            "Irrigation available";
    }


    // Pump

    const pumpOn =
        pump === true ||
        pump === "on" ||
        pump === "ON";

    const pumpState =
        document.getElementById("analyticsPumpState");

    const pumpIndicator =
        document.getElementById("analyticsPumpIndicator");


    if (pumpOn) {

        pumpState.textContent = "ON";

        pumpIndicator.innerHTML =
            "<span></span> Pump is currently running";

    } else {

        pumpState.textContent = "OFF";

        pumpIndicator.innerHTML =
            "<span></span> Pump is currently off";
    }


    // Mode

    const modeText =
        String(mode || "automatic").toUpperCase();

    document.getElementById(
        "analyticsModeLabel"
    ).textContent = modeText;


    // Summary

    document.getElementById("summaryPump").textContent =
        pumpOn ? "ON" : "OFF";

    document.getElementById("summaryMode").textContent =
        modeText;

    document.getElementById("summarySoil").textContent =
        data.soil_status || "--";

    document.getElementById("summaryRain").textContent =
        rainDetected ? "DETECTED" : "NOT DETECTED";


    // Last updated

    const now = new Date();

    document.getElementById("lastUpdated").textContent =
        now.toLocaleTimeString();
}


// ============================================================
// UPDATE CHARTS
// ============================================================

async function updateCharts() {

    try {

        const response =
            await fetch(document.body.dataset.history || "/api/firebase/history");

        if (!response.ok) {
            throw new Error("History request failed");
        }

        const history =
            await response.json();


        const labels =
            history.labels || [];

        const soil =
            history.soil || [];

        const temperature =
            history.temperature || [];

        const humidity =
            history.humidity || [];


        environmentChart.data.labels = labels;

        environmentChart.data.datasets[0].data =
            temperature;

        environmentChart.data.datasets[1].data =
            humidity;

        environmentChart.update("none");


        soilChart.data.labels = labels;

        soilChart.data.datasets[0].data =
            soil;

        soilChart.update("none");

    } catch (error) {

        console.error(
            "Analytics history error:",
            error
        );
    }
}


// ============================================================
// GET CURRENT SENSOR DATA
// ============================================================

async function updateSensors() {

    try {

        const response =
            await fetch(document.body.dataset.sensors || "/api/sensors");

        if (!response.ok) {
            throw new Error("Sensor request failed");
        }

        const data =
            await response.json();

        updateSensorCards(data);

    } catch (error) {

        console.error(
            "Analytics sensor error:",
            error
        );
    }
}


// ============================================================
// INITIALIZE
// ============================================================

document.addEventListener(
    "DOMContentLoaded",
    () => {

        createCharts();

        updateSensors();
        updateCharts();

        setInterval(
            updateSensors,
            2000
        );

        setInterval(
            updateCharts,
            2000
        );
    }
);