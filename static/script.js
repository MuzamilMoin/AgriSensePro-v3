// ============================================================
// AGRISENSE DASHBOARD
// ============================================================

// A customer's dashboard sets these on <body>; the owner's uses the defaults.
const page = document.body.dataset;
const latestUrl = page.latest || "/api/firebase/latest";
const historyUrl = page.history || "/api/history";

function postHeaders() {
    return {
        "Content-Type": "application/json",
        "X-CSRF-Token": page.csrf || ""
    };
}

let environmentChart;
let soilChart;


// ============================================================
// INITIALIZE CHARTS
// ============================================================

function initializeCharts() {

    const environmentCanvas =
        document.getElementById("environmentChart");

    const soilCanvas =
        document.getElementById("soilChart");


    environmentChart = new Chart(
        environmentCanvas,
        {
            type: "line",

            data: {
                labels: [],

                datasets: [
                    {
                        label: "Temperature °C",

                        data: [],

                        borderWidth: 2,

                        tension: 0.35,

                        pointRadius: 2
                    },

                    {
                        label: "Humidity %",

                        data: [],

                        borderWidth: 2,

                        tension: 0.35,

                        pointRadius: 2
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
                        position: "bottom",

                        labels: {
                            boxWidth: 10,

                            font: {
                                size: 10
                            }
                        }
                    }
                },

                scales: {

                    x: {
                        ticks: {
                            maxTicksLimit: 7,

                            font: {
                                size: 9
                            }
                        },

                        grid: {
                            display: false
                        }
                    },

                    y: {
                        beginAtZero: false,

                        ticks: {
                            font: {
                                size: 9
                            }
                        }
                    }

                }
            }
        }
    );


    soilChart = new Chart(
        soilCanvas,
        {
            type: "line",

            data: {
                labels: [],

                datasets: [
                    {
                        label: "Soil Moisture %",

                        data: [],

                        borderWidth: 2,

                        tension: 0.35,

                        fill: true,

                        pointRadius: 2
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

                    x: {
                        ticks: {
                            maxTicksLimit: 7,

                            font: {
                                size: 9
                            }
                        },

                        grid: {
                            display: false
                        }
                    },

                    y: {
                        min: 0,

                        max: 100,

                        ticks: {
                            font: {
                                size: 9
                            }
                        }
                    }

                }
            }
        }
    );
}


// ============================================================
// FETCH CURRENT SENSOR DATA
// ============================================================

async function updateSensors() {

    try {

        const response =
            await fetch(latestUrl);

        if (!response.ok) {
            throw new Error("Sensor API error");
        }

        const data =
            await response.json();


        // Soil moisture readings

        const averageSoilMoisture = Number(
            data.average_soil_moisture ?? data.soil_moisture ?? 0
        );

        // Display average moisture
        document.getElementById("averageSoilMoisture").textContent =
            averageSoilMoisture.toFixed(1);

        // Display each sensor reading
        document.getElementById("soilMoisture1").textContent =
            `${Math.round(Number(data.soil_moisture1 ?? 0))}%`;

        document.getElementById("soilMoisture2").textContent =
            `${Math.round(Number(data.soil_moisture2 ?? 0))}%`;

        document.getElementById("soilMoisture3").textContent =
            `${Math.round(Number(data.soil_moisture3 ?? 0))}%`;

        document.getElementById("soilMoisture4").textContent =
            `${Math.round(Number(data.soil_moisture4 ?? 0))}%`;

        // Update average moisture progress bar
        document.getElementById("soilProgress").style.width =
            `${Math.max(0, Math.min(100, averageSoilMoisture))}%`;

        // Display soil condition
        document.getElementById("soilStatus").textContent =
            data.soil_status;


        // Temperature

        document.getElementById(
            "temperature"
        ).textContent =
            data.temperature.toFixed(1);


        // Humidity

        document.getElementById(
            "humidity"
        ).textContent =
            Math.round(data.humidity);


        document.getElementById(
            "humidityProgress"
        ).style.width =
            `${data.humidity}%`;


        // Light

        document.getElementById(
            "light"
        ).textContent =
            Math.round(data.light);


        document.getElementById(
            "lightProgress"
        ).style.width =
            `${data.light}%`;


        // Light description

        let lightStatus = "Low";

        if (data.light >= 70) {
            lightStatus = "Bright";
        } else if (data.light >= 40) {
            lightStatus = "Moderate";
        }

        document.getElementById(
            "lightStatus"
        ).textContent =
            lightStatus;


        // Rain

        const rainState =
            document.getElementById("rainState");

        const rainDescription =
            document.getElementById("rainDescription");

        const rainIrrigation =
            document.getElementById("rainIrrigation");


        if (data.rain) {

            rainState.textContent =
                "RAIN DETECTED";

            rainState.style.color =
                "#4a87b7";

            rainDescription.textContent =
                "Rain sensor is active";

            rainIrrigation.textContent =
                "PAUSED";

        } else {

            rainState.textContent =
                "NO RAIN";

            rainState.style.color =
                "#4a7257";

            rainDescription.textContent =
                "No rain detected";

            rainIrrigation.textContent =
                data.pump ? "RUNNING" : "READY";
        }


        // Pump

        const pumpState =
            document.getElementById("pumpState");

        const pumpIndicator =
            document.getElementById("pumpIndicator");


        if (data.pump) {

            pumpState.textContent =
                "ON";

            pumpState.classList.add("on");

            pumpIndicator.classList.add("on");

            pumpIndicator.innerHTML =
                "<span></span> Pump is currently running";

        } else {

            pumpState.textContent =
                "OFF";

            pumpState.classList.remove("on");

            pumpIndicator.classList.remove("on");

            pumpIndicator.innerHTML =
                "<span></span> Pump is currently off";
        }


        // Mode

        const mode =
            data.mode.toUpperCase();

        document.getElementById(
            "modeLabel"
        ).textContent =
            mode;

        document.getElementById(
            "modeBadge"
        ).textContent =
            mode;


        // Last update

        document.getElementById(
            "lastUpdated"
        ).textContent =
            data.last_updated ?? data.timestamp ?? "--";;


        // System status

        document.getElementById(
            "statusSoil"
        ).textContent =
            data.soil_status;


        document.getElementById(
            "statusRain"
        ).textContent =
            data.rain ? "YES" : "NO";


        document.getElementById(
            "statusIrrigation"
        ).textContent =
            data.pump ? "PUMP RUNNING" : "STANDBY";


        updateModeButtons(data.mode);


    } catch (error) {

        console.error(
            "Failed to update sensors:",
            error
        );

    }
}


// ============================================================
// FETCH HISTORY
// ============================================================

async function updateCharts() {

    try {

        const response =
            await fetch(historyUrl);

        if (!response.ok) {
            throw new Error("History API error");
        }

        const data =
            await response.json();


        // Environment chart

        environmentChart.data.labels =
            data.labels;

        environmentChart.data.datasets[0].data =
            data.temperature;

        environmentChart.data.datasets[1].data =
            data.humidity;

        environmentChart.update("none");


        // Soil chart

        soilChart.data.labels =
            data.labels;

        soilChart.data.datasets[0].data =
            data.soil;

        soilChart.update("none");


    } catch (error) {

        console.error(
            "Failed to update charts:",
            error
        );

    }
}


// ============================================================
// CHANGE MODE
// ============================================================

async function setMode(mode) {

    clearControlMessage();


    try {

        const response =
            await fetch(
                `${page.api}/mode`,
                {
                    method: "POST",

                    headers: postHeaders(),

                    body: JSON.stringify({
                        mode: mode
                    })
                }
            );


        const result =
            await response.json();


        if (!result.success) {

            showControlMessage(
                result.message
            );

            return;
        }


        updateModeButtons(mode);

        await updateSensors();

    } catch (error) {

        console.error(error);

        showControlMessage(
            "Unable to change system mode."
        );
    }
}


// ============================================================
// UPDATE MODE BUTTONS
// ============================================================

function updateModeButtons(mode) {

    const automaticButton =
        document.getElementById(
            "automaticButton"
        );

    const manualButton =
        document.getElementById(
            "manualButton"
        );


    // The dashboard is view only; the buttons are on the admin screen.
    if (!automaticButton || !manualButton) {
        return;
    }


    automaticButton.classList.remove(
        "active"
    );

    manualButton.classList.remove(
        "active"
    );


    if (mode === "automatic") {

        automaticButton.classList.add(
            "active"
        );

    } else {

        manualButton.classList.add(
            "active"
        );
    }
}


// ============================================================
// PUMP CONTROL
// ============================================================

async function controlPump(action) {

    clearControlMessage();


    try {

        const response =
            await fetch(
                `${page.api}/pump`,
                {
                    method: "POST",

                    headers: postHeaders(),

                    body: JSON.stringify({
                        action: action
                    })
                }
            );


        const result =
            await response.json();


        if (!result.success) {

            showControlMessage(
                result.message
            );

            return;
        }


        await updateSensors();


    } catch (error) {

        console.error(error);

        showControlMessage(
            "Unable to control the pump."
        );
    }
}


// ============================================================
// CONTROL MESSAGE
// ============================================================

function showControlMessage(message) {

    document.getElementById(
        "controlMessage"
    ).textContent =
        message;
}


function clearControlMessage() {

    document.getElementById(
        "controlMessage"
    ).textContent =
        "";
}


// ============================================================
// INITIALIZATION
// ============================================================

function setUpSettings() {
    const form = document.getElementById("settingsForm");

    if (!form) return;

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const message = document.getElementById("settingsMessage");

        try {
            const response = await fetch(`${page.api}/levels`, {
                method: "POST",
                headers: postHeaders(),
                body: JSON.stringify({
                    pump_on_below: document.getElementById("pumpOnBelow").value,
                    pump_off_at: document.getElementById("pumpOffAt").value
                })
            });
            message.textContent = (await response.json()).message || "";
        } catch (error) {
            message.textContent = "Could not save the settings.";
        }
    });
}


async function initializeDashboard() {

    setUpSettings();

    initializeCharts();

    await updateSensors();

    await updateCharts();


    // Update sensor cards every 2 seconds

    setInterval(
        updateSensors,
        2000
    );


    // Update charts every 2 seconds

    setInterval(
        updateCharts,
        2000
    );
}


document.addEventListener(
    "DOMContentLoaded",
    initializeDashboard
);