// Shows whether the sensor hardware is really sending readings.
(() => {

    const url = document.currentScript.dataset.url;

    function show(online) {
        document.body.classList.toggle("offline", !online);

        document.querySelectorAll("[data-online]").forEach((element) => {
            element.textContent =
                online ? element.dataset.online : element.dataset.offline;
        });
    }

    async function check() {
        try {
            const response = await fetch(url, { cache: "no-store" });
            const data = response.ok ? await response.json() : {};
            show(data.online === true);
        } catch (error) {
            show(false);
        }
    }

    check();
    setInterval(check, 5000);

})();
