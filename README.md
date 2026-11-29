# 🌱 AgriSense — Smart Irrigation System

AgriSense is a smart irrigation monitoring and control system designed to monitor agricultural conditions and automate irrigation based on soil moisture and environmental sensor data.

The project currently uses simulated sensor data and Firebase Firestore for storing sensor readings. It is structured so that real sensors and irrigation hardware can be integrated later.

---

## 🚀 Features

- 🌱 Real-time soil moisture monitoring
- 🌡️ Temperature monitoring
- 💧 Humidity monitoring
- 🌧️ Rain detection
- ☀️ Light intensity monitoring
- 🚰 Automatic irrigation control
- 🎛️ Manual pump control
- 🔄 Automatic and manual operating modes
- 🔥 Firebase Firestore integration
- 📊 Historical sensor data
- 📈 Analytics dashboard
- 📋 Dedicated sensor data table
- 🔢 Persistent sensor reading IDs
- 🌐 Flask web application
- 🔄 Automatic Firebase data refresh

---

## 🏗️ Project Structure

```text
AgriSense/
│
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
│
├── firebase-service-account.json
│
├── templates/
│   ├── index.html
│   ├── analytics.html
│   └── sensor_data.html
│
└── static/
    ├── style.css
    ├── script.js
    └── sensor_data.js
```

> `firebase-service-account.json` contains private Firebase credentials and must never be committed to GitHub.

---

## ⚙️ Technologies Used

### Backend

- Python
- Flask
- Firebase Admin SDK
- Google Cloud Firestore

### Frontend

- HTML5
- CSS3
- JavaScript

### Database

- Firebase Firestore

---

## 🔥 Firebase Integration

AgriSense stores sensor readings in a Firestore collection called:

```text
sensor_readings
```

Each sensor reading contains:

| Field | Description |
|---|---|
| `reading_id` | Unique sequential reading number |
| `timestamp` | Firebase server timestamp |
| `soil_moisture` | Soil moisture percentage |
| `temperature` | Temperature |
| `humidity` | Humidity percentage |
| `rain` | Rain detection status |
| `light` | Light intensity |
| `pump` | Pump status |
| `mode` | Automatic or manual |
| `soil_status` | DRY, GOOD, or WET |

---

## 🤖 Automatic Irrigation Logic

The current system uses soil moisture to control irrigation.

### Soil Status

```text
Soil Moisture < 40%
        ↓
      DRY
```

```text
40% - 67%
        ↓
      GOOD
```

```text
68%+
        ↓
      WET
```

When automatic mode is enabled:

- If soil moisture drops below the dry threshold and there is no rain, the pump turns on.
- When soil moisture reaches the safe threshold, the pump turns off.
- If rain is detected, the pump is turned off.

---

## 📊 Application Pages

### Dashboard

```text
/
```

Displays current sensor information and irrigation status.

### Analytics

```text
/analytics
```

Displays historical sensor information and analytics.

### Sensor Data

```text
/sensor-data
```

Displays Firebase sensor readings in a table.

---

## 🔌 API Endpoints

### Current Sensor Data

```text
GET /api/sensors
```

Returns the current simulated sensor state.

### Firebase Latest Reading

```text
GET /api/firebase/latest
```

Returns the latest sensor reading stored in Firebase.

### Firebase History

```text
GET /api/firebase/history
```

Returns historical sensor readings from Firebase.

### Pump Control

```text
POST /api/pump
```

Controls the irrigation pump when manual mode is enabled.

### Mode Control

```text
POST /api/mode
```

Switches between automatic and manual irrigation modes.

### Firebase Connection Test

```text
GET /firebase-test
```

Tests the Firebase Firestore connection.

---

## 🛠️ Installation

### 1. Clone the repository

```bash
git clone https://github.com/YOUR_USERNAME/agrisense-smart-irrigation.git
```

Move into the project:

```bash
cd agrisense-smart-irrigation
```

### 2. Create a virtual environment

Windows:

```powershell
python -m venv venv
```

Activate it:

```powershell
venv\Scripts\activate
```

### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

---

## 🔐 Firebase Configuration

Create a Firebase project and enable Firestore.

Download the Firebase Admin SDK service-account credentials and place the file in the project directory as:

```text
firebase-service-account.json
```

Never upload this file to GitHub.

The file should be excluded through `.gitignore`.

---

## ▶️ Running the Application

Start Flask:

```powershell
python app.py
```

The application will run at:

```text
http://127.0.0.1:5000
```

Open the dashboard in your browser.

---

## 📡 Current Sensor Simulation

Until physical hardware is connected, AgriSense generates simulated sensor readings automatically.

The simulator periodically changes:

- Soil moisture
- Temperature
- Humidity
- Rain
- Light

The readings are then stored in Firebase Firestore.

---

## 🔮 Future Hardware Integration

The project is designed to support physical hardware in the future.

Possible hardware components include:

- ESP32
- Soil moisture sensor
- DHT temperature/humidity sensor
- Rain sensor
- LDR/light sensor
- Relay module
- Water pump

The simulated sensor layer can eventually be replaced with readings received from the physical device.

---

## 🔒 Security

Do not commit any of the following files:

```text
.env
firebase-service-account.json
serviceAccountKey.json
```

Keep Firebase credentials and other secrets outside the Git repository.

---

## 📌 Project Status

**Current status:** Development

### Completed

- Flask backend
- Dashboard
- Sensor simulation
- Automatic irrigation logic
- Manual pump control
- Automatic/manual modes
- Firebase Firestore integration
- Firebase sensor history
- Firebase latest-reading API
- Analytics page
- Sensor data page
- Persistent reading IDs
- Page-to-page navigation

### Planned

- Physical sensor integration
- ESP32 integration
- Real-time hardware communication
- Production deployment
- Authentication and user management

---

## 👨‍💻 Author

**Ali Asghar**

AgriSense — Smart Irrigation System