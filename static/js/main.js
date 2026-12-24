// Constants for timer (if you have the circular timer element)
const FULL_DASH_ARRAY = 283;
const WARNING_THRESHOLD = 10;
const ALERT_THRESHOLD = 5;

const COLOR_CODES = {
    info: { color: "green" },
    warning: { color: "orange", threshold: WARNING_THRESHOLD },
    alert: { color: "red", threshold: ALERT_THRESHOLD }
};

// --- Variables for the simple +/- timer ---
let TIME_LIMIT = 120;
let timeLeft = TIME_LIMIT;
let timerInterval = null;
let remainingPathColor = COLOR_CODES.info.color; // For circular timer if used

// --- Wait for DOM and then jQuery ---
document.addEventListener("DOMContentLoaded", function() {

    // --- Initial Setup for the +/- timer ---
    const timerDisplayElement = document.getElementById("app"); // Assuming this is where timer goes
    if (timerDisplayElement) {
        // You might need to adjust this if you keep the circular timer SVG structure
        timerDisplayElement.innerHTML = `
            <div class="base-timer">
                <span id="base-timer-label" class="base-timer__label">${formatTime(timeLeft)}</span>
            </div>
        `;
        
        timerDisplayElement.innerHTML = `
            <div class="base-timer">
                <svg class="base-timer__svg" viewBox="0 0 100 100">
                    <g class="base-timer__circle">
                        <circle class="base-timer__path-elapsed" cx="50" cy="50" r="45"></circle>
                        <path
                            id="base-timer-path-remaining"
                            stroke-dasharray="${FULL_DASH_ARRAY}"
                            class="base-timer__path-remaining ${remainingPathColor}"
                            d=" M 50, 50 m -45, 0 a 45,45 0 1,0 90,0 a 45,45 0 1,0 -90,0 "
                        ></path>
                    </g>
                </svg>
                <span id="base-timer-label" class="base-timer__label">${formatTime(timeLeft)}</span>
            </div>
        `;
        
    } else {
        console.warn("Timer display element (#app) not found.");
    }

    const startBtn = document.getElementById("start-timer");
    const stopBtn = document.getElementById("stop-timer");
    const increaseBtn = document.getElementById("increase-time");
    const decreaseBtn = document.getElementById("decrease-time");

    if(startBtn) startBtn.addEventListener("click", startTimer);
    if(stopBtn) stopBtn.addEventListener("click", stopTimer);
    if(increaseBtn) increaseBtn.addEventListener("click", () => {
        TIME_LIMIT += 30;
        if (!timerInterval) { // Update display immediately if stopped
            timeLeft = TIME_LIMIT;
            updateDisplay();
        } else { // If running, just update the limit
             TIME_LIMIT = Math.max(0, TIME_LIMIT); // prevent negative limit
        }
    });
   if(decreaseBtn) decreaseBtn.addEventListener("click", () => {
        if (TIME_LIMIT > 30) {
            TIME_LIMIT -= 30;
             if (!timerInterval) { // Update display immediately if stopped
                 timeLeft = TIME_LIMIT;
                updateDisplay();
            } else { // If running, update limit and potentially cap timeLeft
                 TIME_LIMIT = Math.max(0, TIME_LIMIT);
                 timeLeft = Math.min(timeLeft, TIME_LIMIT); // Adjust current time if needed
                 updateDisplay(); // Show immediate effect even if running
            }
        }
    });


    // --- Countdown Timers Setup ---
    const trialsTargetDate = new Date(Date.UTC(2025, 7, 11, 0, 0, 0)); // Aug 11
    const hscTargetDate = new Date(Date.UTC(2025, 9, 16, 0, 0, 0));   // Oct 16
    const trialsDaysEl = document.querySelector("#trials-countdown .days");
    const trialsHoursEl = document.querySelector("#trials-countdown .hours");
    const trialsMinutesEl = document.querySelector("#trials-countdown .minutes");
    const trialsSecondsEl = document.querySelector("#trials-countdown .seconds");
    const hscDaysEl = document.querySelector("#hsc-countdown .days");
    const hscHoursEl = document.querySelector("#hsc-countdown .hours");
    const hscMinutesEl = document.querySelector("#hsc-countdown .minutes");
    const hscSecondsEl = document.querySelector("#hsc-countdown .seconds");

    function formatCountdownUnit(unit) { /* ... (keep this function) ... */
        return String(unit).padStart(2, '0');
    }
    function updateSingleCountdown(targetDate, daysEl, hoursEl, minutesEl, secondsEl) { /* ... (keep this function) ... */
        if (!daysEl || !hoursEl || !minutesEl || !secondsEl) return;
        const now = new Date();
        const difference = targetDate.getTime() - now.getTime();
        if (difference <= 0) { daysEl.textContent = "00"; hoursEl.textContent = "00"; minutesEl.textContent = "00"; secondsEl.textContent = "00"; return; }
        const totalSeconds = Math.floor(difference / 1000);
        const days = Math.floor(totalSeconds / (3600 * 24));
        const hours = Math.floor((totalSeconds % (3600 * 24)) / 3600);
        const minutes = Math.floor((totalSeconds % 3600) / 60);
        const seconds = Math.floor(totalSeconds % 60);
        daysEl.textContent = formatCountdownUnit(days); hoursEl.textContent = formatCountdownUnit(hours); minutesEl.textContent = formatCountdownUnit(minutes); secondsEl.textContent = formatCountdownUnit(seconds);
    }
    function updateAllCountdowns() { /* ... (keep this function) ... */
        updateSingleCountdown(trialsTargetDate, trialsDaysEl, trialsHoursEl, trialsMinutesEl, trialsSecondsEl);
        updateSingleCountdown(hscTargetDate, hscDaysEl, hscHoursEl, hscMinutesEl, hscSecondsEl);
    }

    // --- Draggable Countdown ---
    console.log("Initializing draggable countdown timer...");
    const countdownContainer = document.getElementById('countdown-container');
    const dragHandle = document.getElementById('countdown-drag-handle');
    if (countdownContainer && dragHandle) { /* ... (keep all draggable logic) ... */
        let isDragging = false, currentX, currentY, initialX, initialY, xOffset = 0, yOffset = 0;
        const savedX = localStorage.getItem('countdownPosX'), savedY = localStorage.getItem('countdownPosY');
        if (savedX !== null && savedY !== null) { xOffset = parseInt(savedX, 10); yOffset = parseInt(savedY, 10); console.log("Loading saved countdown position:", savedX, savedY); }
        else { xOffset = window.innerWidth - countdownContainer.offsetWidth - 15; yOffset = 70; console.log("Setting default countdown position."); }
        xOffset = Math.max(0, Math.min(xOffset, window.innerWidth - countdownContainer.offsetWidth));
        yOffset = Math.max(0, Math.min(yOffset, window.innerHeight - countdownContainer.offsetHeight));
        setTranslate(xOffset, yOffset, countdownContainer);
        dragHandle.addEventListener('mousedown', dragStart); document.addEventListener('mouseup', dragEnd); document.addEventListener('mousemove', drag);
        dragHandle.addEventListener('touchstart', dragStart, { passive: false }); document.addEventListener('touchend', dragEnd); document.addEventListener('touchmove', drag, { passive: false });
        function dragStart(e) { e.preventDefault(); if (e.type === "touchstart") { initialX = e.touches[0].clientX - xOffset; initialY = e.touches[0].clientY - yOffset; } else { initialX = e.clientX - xOffset; initialY = e.clientY - yOffset; } if (e.target === dragHandle) { isDragging = true; dragHandle.style.cursor = 'grabbing'; console.log("Drag Start"); } }
        function dragEnd(e) { if (isDragging) { initialX = currentX; initialY = currentY; isDragging = false; dragHandle.style.cursor = 'grab'; console.log("Drag End - Saving position:", xOffset, yOffset); localStorage.setItem('countdownPosX', xOffset); localStorage.setItem('countdownPosY', yOffset); } }
        function drag(e) { if (isDragging) { e.preventDefault(); if (e.type === "touchmove") { currentX = e.touches[0].clientX - initialX; currentY = e.touches[0].clientY - initialY; } else { currentX = e.clientX - initialX; currentY = e.clientY - initialY; } const containerWidth = countdownContainer.offsetWidth, containerHeight = countdownContainer.offsetHeight; const maxX = window.innerWidth - containerWidth, maxY = window.innerHeight - containerHeight; currentX = Math.max(0, Math.min(currentX, maxX)); currentY = Math.max(0, Math.min(currentY, maxY)); xOffset = currentX; yOffset = currentY; setTranslate(currentX, currentY, countdownContainer); } }
        function setTranslate(xPos, yPos, el) { el.style.left = `${xPos}px`; el.style.top = `${yPos}px`; }
        console.log("Draggable countdown initialized.");
    } else { console.warn("Countdown container or drag handle not found, draggable NOT initialized."); }

    // --- Start Countdown Timers Update Interval ---
    if (trialsDaysEl || hscDaysEl) { // Check if any countdown element exists
        updateAllCountdowns();
        setInterval(updateAllCountdowns, 1000);
        console.log("Countdown timer update interval started.");
    } else { console.warn("Countdown display elements not found, timer update interval not started."); }


    // --- Menu Toggle ---
    const menuToggle = document.querySelector('.menu-toggle');
    if (menuToggle) {
        menuToggle.addEventListener('click', togglePopup);
    } else {
         console.warn("Menu toggle button not found.");
    }

    console.log("Base DOMContentLoaded setup complete. Initializing jQuery dependent features...");

    // --- Use jQuery after ensuring it's loaded ---
    if (typeof jQuery !== 'undefined') {
        console.log("jQuery loaded. Initializing dropdown, progress bar, hover logic...");
        initializeJQueryFeatures();
    } else {
        console.error("jQuery not loaded!");
    }

}); // End DOMContentLoaded

// --- Timer Functions ---
function startTimer() {
    if (timerInterval) return; // Already running
    console.log("Starting timer with limit:", TIME_LIMIT);
    // Ensure timeLeft starts correctly, especially after adjustments while stopped
    if (timeLeft <= 0 || timeLeft > TIME_LIMIT) {
         timeLeft = TIME_LIMIT;
    }
    updateDisplay(); // Show initial time immediately

    timerInterval = setInterval(() => {
        timeLeft -= 1;
        updateDisplay();

        if (timeLeft <= 0) {
            console.log("Timer finished.");
            stopTimer();
            // Optionally add an alert or sound
             // alert("Time's up!");
        }
    }, 1000);
}

function stopTimer() {
    if (timerInterval) {
        console.log("Stopping timer at:", formatTime(timeLeft));
        clearInterval(timerInterval);
        timerInterval = null;
    }
}

function formatTime(time) {
    const minutes = Math.floor(time / 60);
    let seconds = time % 60;
    if (seconds < 10) seconds = `0${seconds}`;
    return `${minutes}:${seconds}`;
}

function updateDisplay() {
    const timerLabel = document.getElementById("base-timer-label");
    if (timerLabel) {
        timerLabel.innerText = formatTime(timeLeft);
    }
    // If using the circular timer SVG, update its path
    const pathRemaining = document.getElementById("base-timer-path-remaining");
     if (pathRemaining) {
         const timeFraction = TIME_LIMIT > 0 ? timeLeft / TIME_LIMIT : 0;
         const dashOffset = (timeFraction * FULL_DASH_ARRAY);
         pathRemaining.setAttribute("stroke-dasharray", `${dashOffset.toFixed(0)} ${FULL_DASH_ARRAY}`);
         // Update color based on thresholds (add logic here if needed)
     }
}

// --- Menu Toggle Function ---
function togglePopup() {
    var popup = document.getElementById("popupMenu");
    if(popup) {
        popup.classList.toggle("show");
    }
}


// --- Function for jQuery dependent features ---
function initializeJQueryFeatures() {
    $(document).ready(function() { // Ensure jQuery is ready
        console.log("jQuery ready. Setting up UI components and dashboard.");

        // Initialize Semantic UI components
        $('.ui.dropdown').dropdown();
        $('#progress-bar').progress(); // Initialize progress bar

        // Store chart instances (add new ones)
        let chartInstances = {
            subjectChart: null,
            moduleIqChart: null,
            activityChart: null,    // NEW
            difficultyChart: null, // NEW
            lengthChart: null,     // NEW
            yearChart: null        // NEW
        };
        const PALETTE = {
            primary_teal_bg: 'rgba(0, 128, 128, 0.6)', // Teal BG
            primary_teal_border: 'rgba(0, 128, 128, 1)',  // Teal Border
            secondary_blue_bg: 'rgba(77, 182, 172, 0.6)', // Lighter Blue-Green BG
            secondary_blue_border: 'rgba(77, 182, 172, 1)',  // Lighter Blue-Green Border
            accent_cyan_bg: 'rgba(38, 166, 154, 0.6)', // Medium Cyan BG
            accent_cyan_border: 'rgba(38, 166, 154, 1)',  // Medium Cyan Border
            light_accent_bg: 'rgba(178, 223, 219, 0.6)', // Very Light BG
            light_accent_border: 'rgba(178, 223, 219, 1)',  // Very Light Border
             // Add more if needed for Pie/Doughnut sections
             pie_colors: [
                'rgba(0, 128, 128, 0.7)',    // Teal
                'rgba(77, 182, 172, 0.7)',    // Lighter Blue-Green
                'rgba(38, 166, 154, 0.7)',    // Medium Cyan
                'rgba(128, 203, 196, 0.7)',   // Lighter version
                'rgba(178, 223, 219, 0.7)',   // Even Lighter
             ],
             pie_borders: [
                'rgba(0, 128, 128, 1)',
                'rgba(77, 182, 172, 1)',
                'rgba(38, 166, 154, 1)',
                'rgba(128, 203, 196, 1)',
                'rgba(178, 223, 219, 1)',
             ]
        };

        // Set progress bar width using JS (Keep this)
        const progressBar = $('#progress-bar');
        const percent = progressBar.data('percent');
        if (progressBar.length && percent !== undefined) {
            console.log("Setting progress bar width to:", percent + '%');
            progressBar.find('.bar').css('width', percent + '%');
            progressBar.find('.progress').text(percent + '%');
            $('#progress-bar').progress('set percent', percent); // Sync with SUI
        } else {
            console.warn("Progress bar (#progress-bar) or data-percent attribute not found.");
        }


        // --- Chart Reading/Parsing Helper ---
        // Extracts data safely from attributes
        function getChartDataFromCanvas(canvasId) {
            const canvas = document.getElementById(canvasId);
            let labels = [];
            let counts = [];
            let error = null;

            if (!canvas) {
                error = `${canvasId} canvas not found.`;
                return { labels, counts, error };
            }
            if (!canvas.hasAttribute('data-labels') || !canvas.hasAttribute('data-counts')) {
                error = `${canvasId} canvas missing required data attributes.`;
                // Optionally clear if exists but lacks data
                try { const ctx = canvas.getContext('2d'); ctx.clearRect(0, 0, canvas.width, canvas.height); } catch(e){}
                return { labels, counts, error };
            }

            const labelsJson = canvas.getAttribute('data-labels');
            const countsJson = canvas.getAttribute('data-counts');

            try {
                if (labelsJson && labelsJson.trim() !== '') {
                     labels = JSON.parse(labelsJson);
                } else {
                    console.warn(`${canvasId} labelsJson was empty or invalid.`);
                }
                 if (countsJson && countsJson.trim() !== '') {
                     counts = JSON.parse(countsJson);
                 } else {
                      console.warn(`${canvasId} countsJson was empty or invalid.`);
                 }
                 // Basic validation
                 if (!Array.isArray(labels) || !Array.isArray(counts) || labels.length !== counts.length) {
                      console.warn(`${canvasId} parsed data is invalid or mismatched.`);
                      labels = []; counts = []; // Reset on mismatch
                      error = `${canvasId} data mismatch or invalid structure after parsing.`;
                 } else if (labels.length === 0) {
                     console.log(`${canvasId} data parsed successfully but contains no data points.`);
                     error = `${canvasId} no data points.` // Not necessarily an error, but useful info
                 }

            } catch (e) {
                error = `Error parsing JSON for ${canvasId}: ${e}. labelsJson="${labelsJson}", countsJson="${countsJson}"`;
                labels = []; counts = []; // Reset on error
            }

            return { labels, counts, error };
        }


        // --- Individual Chart Creation Functions ---

        function createActivityChart() {
            const canvasId = 'activityChart';
            const canvas = document.getElementById(canvasId); // Needed for context
            if (chartInstances[canvasId]) { chartInstances[canvasId].destroy(); chartInstances[canvasId] = null;} // Destroy previous
            if (!canvas) return; // Exit if no canvas element found by helper
            const ctx = canvas.getContext('2d');

            const { labels, counts, error } = getChartDataFromCanvas(canvasId);

            if (error && labels.length === 0) { // Only log error if no data was usable
                 console.error("Activity Chart:", error);
                 ctx.clearRect(0, 0, canvas.width, canvas.height); // Clear canvas on error/no data
                 return;
            }
            if (labels.length === 0) {
                 console.log("No data to display for Activity Chart.");
                 ctx.clearRect(0, 0, canvas.width, canvas.height); // Clear canvas
                 return;
            }

            console.log("Creating Activity Chart...");
            try {
                chartInstances[canvasId] = new Chart(ctx, {
                    type: 'line',
                    data: {
                        labels: labels,
                        datasets: [{
                            label: 'Responses per Day',
                            data: counts,
                            borderColor: PALETTE.primary_teal_border,
                            backgroundColor: PALETTE.primary_teal_bg,
                            tension: 0.1, // Slight curve
                            fill: true
                        }]
                    },
                    options: {
                        responsive: true, maintainAspectRatio: false,
                        scales: { y: { beginAtZero: true, ticks: { stepSize: 1 } } }, // Ensure integer steps for counts
                        plugins: { legend: { display: false }, title: { display: false } }
                    }
                });
            } catch(e) {
                 console.error("Error initializing Activity Chart:", e);
                 ctx.clearRect(0, 0, canvas.width, canvas.height);
            }
        }

        function createDifficultyChart() {
            const canvasId = 'difficultyChart';
            const canvas = document.getElementById(canvasId);
            if (chartInstances[canvasId]) { chartInstances[canvasId].destroy(); chartInstances[canvasId] = null;}
            if (!canvas) return;
            const ctx = canvas.getContext('2d');
            const { labels, counts, error } = getChartDataFromCanvas(canvasId);

            if (error && labels.length === 0) { console.error("Difficulty Chart:", error); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }
            if (labels.length === 0) { console.log("No data for Difficulty Chart."); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }

             console.log("Creating Difficulty Chart...");
            try {
                chartInstances[canvasId] = new Chart(ctx, {
                    type: 'bar',
                    data: {
                        labels: labels, // Should be like ["Q1", "Q2", ...]
                        datasets: [{
                            label: 'Responses per Question No.',
                            data: counts,
                            backgroundColor: PALETTE.secondary_blue_bg,
                            borderColor: PALETTE.secondary_blue_border,
                            borderWidth: 1
                        }]
                    },
                     options: { responsive: true, maintainAspectRatio: false, scales: { y: { beginAtZero: true, ticks: { stepSize: 1 } } }, plugins: { legend: { display: false }, title: { display: false } } }
                });
            } catch(e) { console.error("Error initializing Difficulty Chart:", e); ctx.clearRect(0, 0, canvas.width, canvas.height); }
        }

        function createLengthChart() {
            const canvasId = 'lengthChart';
            const canvas = document.getElementById(canvasId);
            if (chartInstances[canvasId]) { chartInstances[canvasId].destroy(); chartInstances[canvasId] = null;}
            if (!canvas) return;
            const ctx = canvas.getContext('2d');
            const { labels, counts, error } = getChartDataFromCanvas(canvasId);

            if (error && labels.length === 0) { console.error("Length Chart:", error); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }
             if (labels.length === 0) { console.log("No data for Length Chart."); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }

            console.log("Creating Length Chart...");
            try {
                chartInstances[canvasId] = new Chart(ctx, {
                    type: 'pie',
                    data: {
                        labels: labels, // Should be 'Short', 'Medium', 'Long'
                        datasets: [{
                            label: 'Response Length Distribution',
                            data: counts,
                            backgroundColor:  PALETTE.pie_colors,
                            borderColor: PALETTE.pie_borders,
                            borderWidth: 1
                        }]
                    },
                    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'top' }, title: { display: false } } }
                });
            } catch(e) { console.error("Error initializing Length Chart:", e); ctx.clearRect(0, 0, canvas.width, canvas.height); }
        }

         function createYearChart() {
            const canvasId = 'yearChart';
            const canvas = document.getElementById(canvasId);
             if (chartInstances[canvasId]) { chartInstances[canvasId].destroy(); chartInstances[canvasId] = null;}
            if (!canvas) return;
            const ctx = canvas.getContext('2d');
            const { labels, counts, error } = getChartDataFromCanvas(canvasId);

             if (error && labels.length === 0) { console.error("Year Chart:", error); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }
             if (labels.length === 0) { console.log("No data for Year Chart."); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }

             console.log("Creating Year Chart...");
             try {
                 chartInstances[canvasId] = new Chart(ctx, {
                    type: 'bar',
                    data: {
                        labels: labels, // Should be years as strings
                        datasets: [{
                            label: 'Responses per Year',
                            data: counts,
                             backgroundColor: PALETTE.accent_cyan_bg, // Orange
                             borderColor: PALETTE.accent_cyan_border,
                            borderWidth: 1
                        }]
                    },
                    options: { responsive: true, maintainAspectRatio: false, scales: { y: { beginAtZero: true, ticks: { stepSize: 1 } } }, plugins: { legend: { display: false }, title: { display: false } } }
                 });
            } catch(e) { console.error("Error initializing Year Chart:", e); ctx.clearRect(0, 0, canvas.width, canvas.height); }
        }

        // --- Keep Existing Chart Functions (using the helper now) ---
        function createSubjectChart() {
            const canvasId = 'subjectChart';
             const canvas = document.getElementById(canvasId);
            if (chartInstances[canvasId]) { chartInstances[canvasId].destroy(); chartInstances[canvasId] = null;}
             if (!canvas) return;
             const ctx = canvas.getContext('2d');
            const { labels, counts, error } = getChartDataFromCanvas(canvasId);

             if (error && labels.length === 0) { console.error("Subject Chart:", error); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }
             if (labels.length === 0) { console.log("No data for Subject Chart."); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }

             console.log("Creating Subject Chart...");
            try {
                chartInstances[canvasId] = new Chart(ctx, { /* ... Doughnut options ... */
                      type: 'doughnut',
                      data: {
                          labels: labels, datasets: [{
                          label: 'Responses per Subject', data: counts,
                          backgroundColor: PALETTE.pie_colors,
                          borderColor: PALETTE.pie_borders, borderWidth: 1
                      }]},
                      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'top' }, title: { display: false } } }
                 });
            } catch(e) { console.error("Error initializing Subject Chart:", e); ctx.clearRect(0, 0, canvas.width, canvas.height); }
        }

        function createModuleIqChart() {
            const canvasId = 'moduleIqChart';
             const canvas = document.getElementById(canvasId);
             if (chartInstances[canvasId]) { chartInstances[canvasId].destroy(); chartInstances[canvasId] = null;}
             if (!canvas) return;
             const ctx = canvas.getContext('2d');
            const { labels, counts, error } = getChartDataFromCanvas(canvasId);

            if (error && labels.length === 0) { console.error("Module/IQ Chart:", error); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }
             if (labels.length === 0) { console.log("No data for Module/IQ Chart."); ctx.clearRect(0, 0, canvas.width, canvas.height); return; }

            console.log("Creating Module/IQ Chart...");
             try {
                chartInstances[canvasId] = new Chart(ctx, { /* ... Horizontal Bar options ... */
                    type: 'bar',
                    data: { labels: labels, datasets: [{ label: 'Responses per Module.IQ', data: counts, backgroundColor: PALETTE.primary_teal_bg, borderColor: PALETTE.primary_teal_border, borderWidth: 1 }] },
                    options: { responsive: true, maintainAspectRatio: false, indexAxis: 'y', scales: { x: { beginAtZero: true } }, plugins: { legend: { display: false }, title: { display: false } } }
                });
             } catch(e) { console.error("Error initializing Module/IQ Chart:", e); ctx.clearRect(0, 0, canvas.width, canvas.height); }
        }


        // --- Dashboard Hover Logic (Modified to call all charts) ---
        let hideDashboardTimer = null;
        const dashboardPopup = $("#dashboardPopup");
        const innerCircle = $("#innerCircle");
        const svgElements = $("#outerCircle, #borderPath, #textGroup");
        const elementsToHide = $("header, main, #app, .fixed-controls, #countdown-container, .menu-toggle, footer");

        function showDashboard() {
            clearTimeout(hideDashboardTimer);
            hideDashboardTimer = null;
            console.log("Showing dashboard...");

            svgElements.addClass("active");
            elementsToHide.addClass("invisible");
            $("#popupMenu").removeClass("show");

            if (!dashboardPopup.hasClass("visible")) {
                dashboardPopup.addClass("visible");
                setTimeout(() => {
                    console.log("Attempting to create ALL charts...");
                    // Call all chart creation functions
                    createActivityChart();
                    createLengthChart();
                    createDifficultyChart();
                    createSubjectChart();
                    createModuleIqChart();
                    createYearChart();

                    // Ensure progress bar is correctly displayed
                    const currentPercent = $('#progress-bar').data('percent');
                    $('#progress-bar').progress('set percent', currentPercent);
                }, 75); // Increased delay slightly to allow DOM update
            }
        }

        function startHideTimer() { /* ... Keep this function as is ... */
            clearTimeout(hideDashboardTimer);
            console.log("Starting hide timer...");
            hideDashboardTimer = setTimeout(() => {
                console.log("Executing hide...");
                svgElements.removeClass("active");
                elementsToHide.removeClass("invisible");
                dashboardPopup.removeClass("visible");
                // Optional: Destroy charts (consider if needed for performance)
                // Object.values(chartInstances).forEach(chart => { if(chart) chart.destroy(); });
                // chartInstances = { subjectChart: null, ... }; // Reset instances
            }, 300);
        }

        // --- Attach Event Listeners for Hover (Keep as is) ---
        innerCircle.on('mouseenter', showDashboard);
        innerCircle.on('mouseleave', startHideTimer);
        dashboardPopup.on('mouseenter', () => {
            console.log("Mouse entered dashboard, cancelling hide timer.");
            clearTimeout(hideDashboardTimer);
            hideDashboardTimer = null;
        });
        dashboardPopup.on('mouseleave', startHideTimer);

        console.log("Dashboard hover logic attached.");

    }); // End jQuery $(document).ready
}