// Behaviour of the scanner page (casman/templates/scanner/scanner.html).
// Values that come from the server are in window.CASMAN_SCANNER, set by the page.

// Theme management
function toggleTheme() {
    document.body.classList.toggle('dark-mode');
    // Save preference to localStorage
    const isDark = document.body.classList.contains('dark-mode');
    localStorage.setItem('theme', isDark ? 'dark' : 'light');
}

// Load saved theme on page load
window.addEventListener('DOMContentLoaded', () => {
    const savedTheme = localStorage.getItem('theme');
    if (savedTheme === 'dark') {
        document.body.classList.add('dark-mode');
    }
    // Initialize guide to show all workflows
    updateGuideDisplay();

    // Check for URL parameters to auto-navigate to specific action
    const urlParams = new URLSearchParams(window.location.search);
    const partParam = urlParams.get('part');
    const actionParam = urlParams.get('action');

    if (partParam && actionParam === 'history') {
        // Auto-navigate to history view and populate with part number
        selectAction('history');
        setTimeout(() => {
            selectHistoryMethod('text');
            setTimeout(() => {
                document.getElementById('history-part-input').value = partParam;
                fetchPartHistory();
            }, 100);
        }, 100);
    }
});

// Global state
let state = {
    action: null,          // 'connect' or 'disconnect'
    method: null,          // 'barcode', 'camera', 'manual'
    currentStep: null,     // Current step/page being displayed
    firstPart: null,       // {part_number, part_type, polarization}
    secondPart: null,      // {part_number, part_type, polarization}
    connections: [],       // For disconnect mode
    snapChassis: null,       // SNAP chassis number (1-4)
    snapSlot: null,        // SNAP slot letter (A-K)
    snapPort: null,        // SNAP port number (0-11)
    removePart: null,      // Part being removed
    removeConnections: [], // Connections to be removed
    notePart: null        // Part to add note to
};

// Show a message in a status area. kind: 'info', 'success' or 'error'.
function showStatus(target, kind, text) {
    const el = typeof target === 'string' ? document.getElementById(target) : target;
    if (el) el.innerHTML = `<div class="status-${kind} status-message">${text}</div>`;
}

// The status area of the entry screen in use (barcode or manual).
function entryStatus() {
    return document.getElementById(state.method === 'barcode' ? 'barcode-status' : 'manual-status');
}

// One delayed step at a time on the entry screen: a new scan cancels the
// one still waiting, so an old timer cannot wipe a newer message.
let entryTimer = null;
function entryLater(fn, ms) {
    clearTimeout(entryTimer);
    entryTimer = setTimeout(fn, ms);
}

// Make the entry screen ready for the next part.
function rearmEntry() {
    if (state.method === 'barcode') {
        setupBarcodeInput();
    } else if (state.method === 'manual') {
        setupManualEntry();
    }
}

// What to send when a part is scanned or entered for connect / disconnect.
// When connecting, the server also applies the connection rules, so a part
// that cannot be used is refused at the scan.
function validateRequest(partNumber) {
    const body = {part_number: partNumber};
    if (state.action === 'connect') {
        if (state.firstPart) {
            body.connect_from = state.firstPart.part_number;
        } else {
            body.as_source = true;
        }
    }
    return body;
}

// Function to switch between barcode and manual entry
function switchToManualEntry() {
    state.method = 'manual';
    setupManualEntry();
    goToStep('manual');
}

function switchToBarcodeEntry() {
    state.method = 'barcode';
    setupBarcodeInput();
    goToStep('barcode');
}

// Part types and configuration from server
const { partTypes, connectionChain, partPrefixes, terminalType } = window.CASMAN_SCANNER;

// Part types a part number can be typed in for (a SNAP input has its own picker).
const entryTypes = partTypes.filter(type => type !== terminalType);

async function postJson(url, body) {
    const response = await fetch(url, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)
    });
    return response.json();
}

// =====================================================================
// Part entry: the one box every workflow uses to take a part number.
//
// A screen has an empty <div id="NAME-entry">. mountPartEntry(NAME, opts)
// fills it with a scan box (opts.mode 'barcode') or with the
// type / polarization / number picker (opts.mode 'manual'), and calls
// opts.onPart(partNumber, entry) when a part number has been given.
//
//   opts.label        text above the scan box or the number box
//   opts.types        manual: the part types offered
//   opts.fixedType    manual: type already known, so only the number is asked
//   opts.fixedPol     manual: polarization that goes with fixedType
//                     (leave out for a number without polarization)
//   opts.submitLabel  manual: text on the submit button
//   opts.onType       manual: called with the chosen type; return true to
//                     take over from here (the SNAP picker does)
//   opts.numericKeys  barcode: ask phones for the number keypad
//
// entry.status(kind, text) shows a message under the box.
// =====================================================================
function partNumberFrom(type, pol, number) {
    return `${partPrefixes[type]}${String(number).trim().padStart(5, '0')}${pol ? 'P' + pol : ''}`;
}

function mountPartEntry(name, opts) {
    const box = document.getElementById(`${name}-entry`);
    const el = (suffix) => document.getElementById(`${name}-${suffix}`);
    const entry = {
        name,
        type: opts.fixedType || null,
        pol: opts.fixedPol || null,
        status: (kind, text) => showStatus(`${name}-status`, kind, text)
    };

    if (opts.mode === 'barcode') {
        box.innerHTML = `
            <div class="input-group">
                <label for="${name}-input">${opts.label || 'Scan or Type Part Number:'}</label>
                <input type="text" id="${name}-input" placeholder="Scan barcode..." autocomplete="off"${opts.numericKeys ? ' inputmode="numeric" pattern="[0-9]*"' : ''}>
            </div>
            <div id="${name}-status"></div>`;
        const input = el('input');
        input.onkeypress = (e) => {
            const partNumber = input.value.trim().toUpperCase();
            if (e.key === 'Enter' && partNumber) opts.onPart(partNumber, entry);
        };
        setTimeout(() => input.focus(), 100);
        return entry;
    }

    const fixed = Boolean(opts.fixedType);
    box.innerHTML = `
        <div class="input-group${fixed ? ' hidden' : ''}">
            <label>Select Part Type:</label>
            <div id="${name}-types" class="button-grid"></div>
        </div>
        <div id="${name}-pol-group" class="input-group hidden">
            <label>Select Polarization:</label>
            <div id="${name}-pols" class="button-grid">
                <button data-pol="1">Polarization 1</button>
                <button data-pol="2">Polarization 2</button>
            </div>
        </div>
        <div id="${name}-number-group" class="input-group hidden">
            <label for="${name}-input">${opts.label || 'Enter Part Number:'}</label>
            <input type="number" id="${name}-input" placeholder="Enter number..." min="1" max="99999" inputmode="numeric" pattern="[0-9]*">
            <button id="${name}-submit" class="submit-button" style="margin-top: 10px; width: 100%;">${opts.submitLabel || 'Submit Part'}</button>
        </div>
        <div id="${name}-status"></div>`;
    const input = el('input');
    const mark = (group, chosen) => group.querySelectorAll('button').forEach(
        button => button.classList.toggle('button-selected', button === chosen));
    const askNumber = () => {
        el('number-group').classList.remove('hidden');
        input.placeholder = `e.g., 1 for ${partNumberFrom(entry.type, entry.pol, 1)}`;
        setTimeout(() => input.focus(), 100);
    };

    (opts.types || []).forEach(type => {
        const button = document.createElement('button');
        button.textContent = type;
        button.onclick = () => {
            mark(el('types'), button);
            if (opts.onType && opts.onType(type)) return;
            entry.type = type;
            entry.pol = null;
            mark(el('pols'), null);
            el('pol-group').classList.remove('hidden');
            el('number-group').classList.add('hidden');
        };
        el('types').appendChild(button);
    });
    el('pols').querySelectorAll('button').forEach(button => {
        button.onclick = () => {
            entry.pol = button.dataset.pol;
            mark(el('pols'), button);
            askNumber();
        };
    });

    const submit = () => {
        const number = input.value.trim();
        if (!(parseInt(number, 10) > 0)) {
            entry.status('error', 'Please enter a number');
            return;
        }
        opts.onPart(partNumberFrom(entry.type, entry.pol, number), entry);
    };
    el('submit').onclick = submit;
    input.onkeypress = (e) => { if (e.key === 'Enter') submit(); };
    input.oninput = () => el('submit').classList.toggle('button-ready', Boolean(input.value.trim()));
    if (fixed) askNumber();
    return entry;
}

// Navigation functions
function goToStep(step) {
    document.querySelectorAll('.section').forEach(el => {
        el.classList.add('hidden');
        el.classList.remove('active');
    });
    const stepEl = document.getElementById('step-' + step);
    stepEl.classList.remove('hidden');
    stepEl.classList.add('active');
    state.currentStep = step;
}

// Update guide display based on current action
function updateGuideDisplay() {
    const workflows = document.querySelectorAll('[data-workflow]');
    const rowHeaders = document.querySelectorAll('.guide-row-header');

    if (!state.action) {
        // Show all workflows and row headers on main menu
        workflows.forEach(el => el.style.display = '');
        rowHeaders.forEach(el => el.style.display = '');
    } else {
        // Hide row headers
        rowHeaders.forEach(el => el.style.display = 'none');

        // Show only the workflow matching current action
        workflows.forEach(el => {
            if (el.getAttribute('data-workflow') === state.action) {
                el.style.display = '';
            } else {
                el.style.display = 'none';
            }
        });
    }
}

function selectAction(action) {
    state.action = action;

    // Update guide to show only this workflow
    updateGuideDisplay();

    // Set workflow title
    const workflowTitleEl = document.getElementById('workflow-title');
    if (workflowTitleEl) {
        const titleMap = {
            connect: 'Connect Parts',
            disconnect: 'Disconnect Parts',
            remove: 'Remove Part',
            replace: 'Replace Part',
            history: 'Part History',
            'assign-position': 'Assign Antenna Position',
            backboard: 'Connect Backboard',
            'add-note': 'Insert Part Notes'
        };
        workflowTitleEl.textContent = titleMap[action] || '';
        workflowTitleEl.classList.remove('hidden');
    }

    // History action goes directly to history view
    if (action === 'history') {
        goToStep('history');
        // Focus on input field
        setTimeout(() => {
            document.getElementById('history-part-input').focus();
        }, 100);
        return;
    }

    // Remove action goes to method selection
    if (action === 'remove') {
        goToStep('remove-method');
        return;
    }

    // Replace action goes to method selection
    if (action === 'replace') {
        goToStep('replace-method');
        return;
    }

    // Assign position action goes to method selection
    if (action === 'assign-position') {
        goToStep('assign-position-method');
        return;
    }

    // Connect Backboard has its own screens
    if (action === 'backboard') {
        backboardStart();
        return;
    }

    // Add note action goes to method selection
    if (action === 'add-note') {
        goToStep('add-note-method');
        return;
    }

    document.getElementById('action-display').textContent = 
        `Selected: ${action.toUpperCase()} parts`;
    goToStep('method');
}

function selectMethod(method) {
    state.method = method;

    if (method === 'barcode') {
        setupBarcodeInput();
        goToStep('barcode');
    } else if (method === 'manual') {
        setupManualEntry();
        goToStep('manual');
    }
}

function resetScanner() {
    state = {
        action: null,
        method: null,
        currentStep: null,
        firstPart: null,
        secondPart: null,
        connections: [],
        snapChassis: null,
        snapSlot: null,
        snapPort: null,
        removePart: null,
        removeConnections: [],
        replaceOldPart: null,
        replaceNewPart: null,
        replaceConnectedPart: null,
        replaceAllConnections: [],
        notePart: null
    };
    // Clear all button selections
    document.querySelectorAll('.button-selected').forEach(btn => {
        btn.classList.remove('button-selected');
    });
    // Clear history input and results
    const historyInput = document.getElementById('history-part-input');
    const historyResults = document.getElementById('history-results');
    if (historyInput) historyInput.value = '';
    if (historyResults) historyResults.innerHTML = '';

    // Hide workflow title
    const workflowTitleEl = document.getElementById('workflow-title');
    if (workflowTitleEl) {
        workflowTitleEl.textContent = '';
        workflowTitleEl.classList.add('hidden');
    }

    // Reset guide to show all workflows
    updateGuideDisplay();

    goToStep('action');
}

function continueScanning() {
    // Keep the action and method, but reset the parts
    const currentAction = state.action;
    const currentMethod = state.method;

    state = {
        action: currentAction,
        method: currentMethod,
        firstPart: null,
        secondPart: null,
        connections: []
    };

    // Clear all button selections
    document.querySelectorAll('.button-selected').forEach(btn => {
        btn.classList.remove('button-selected');
    });

    // Go directly to the scanning step
    if (currentMethod === 'barcode') {
        setupBarcodeInput();
        goToStep('barcode');
    } else if (currentMethod === 'manual') {
        setupManualEntry();
        goToStep('manual');
    }
}

// Barcode reader mode
function setupBarcodeInput() {
    const instructions = document.getElementById('barcode-instructions');

    if (state.action === 'connect') {
        if (!state.firstPart) {
            instructions.innerHTML = 'Scan FIRST part (source of connection)';
        } else {
            const nextPartType = getNextPartInChain(state.firstPart.part_type);
            let extraInfo = '';
            if (nextPartType === 'BACBOARD') {
                extraInfo = '<br>Can scan barcode OR use manual entry button';
            }
            instructions.innerHTML = `
                <strong>Just scanned:</strong> ${state.firstPart.part_number}<br>
                <strong>Connecting to:</strong> ${nextPartType}${extraInfo}<br>
                Scan the ${nextPartType} part
            `;
        }
    } else {
        instructions.textContent = 'Scan part to disconnect';
    }

    mountPartEntry('barcode', {mode: 'barcode', numericKeys: true, onPart: processPart});
}

// Determine next part type in the connection chain
function getNextPartInChain(currentType) {
    // Use the connection chain from server config
    return connectionChain[currentType] || partTypes[partTypes.length - 1];
}

// A part scanned or entered for connect / disconnect.
async function processPart(partNumber, entry) {
    clearTimeout(entryTimer);
    entry.status('info', '⏳ Validating part...');

    try {
        const result = await postJson('/scanner/api/validate-part', validateRequest(partNumber));

        if (result.success) {
            handlePartScanned({
                part_number: result.part_number,
                part_type: result.part_type,
                polarization: result.polarization,
                existing_connections: result.existing_connections || []
            });
        } else {
            entry.status('error', result.error);
            if (state.method === 'barcode') entryLater(setupBarcodeInput, 4000);
        }
    } catch (error) {
        let errorMsg = error.message;
        if (errorMsg.includes('Failed to fetch') || errorMsg.includes('Load failed') || errorMsg.includes('NetworkError')) {
            errorMsg = 'Cannot connect to server. Check network connection and server URL.';
        }
        entry.status('error', errorMsg);
    }
}

// Manual entry mode
function setupManualEntry() {
    const instructions = document.getElementById('manual-instructions');
    let types = partTypes;   // disconnect: every type, SNAP included

    if (state.action === 'connect') {
        if (!state.firstPart) {
            instructions.textContent = '⌨️ Enter FIRST part details (source)';
            types = entryTypes;   // nothing is connected from a SNAP input
        } else {
            const nextPartType = getNextPartInChain(state.firstPart.part_type);
            instructions.innerHTML = `
                <strong>Just scanned:</strong> ${state.firstPart.part_number}<br>
                <strong>Connecting to:</strong> ${nextPartType}<br>
                Enter part number for ${nextPartType}
            `;
            types = [nextPartType];
        }
    } else {
        instructions.textContent = '⌨️ Enter part details to disconnect';
    }

    mountPartEntry('manual', {
        mode: 'manual',
        types,
        onPart: processPart,
        onType: (type) => {
            if (type !== terminalType) return false;
            openSnapPicker();
            return true;
        }
    });
}

// A SNAP input is chosen by chassis, slot and port instead of being typed.
function openSnapPicker() {
    document.getElementById('step-manual').classList.add('hidden');
    document.getElementById('step-snap-selection').classList.remove('hidden');

    const displayDiv = document.getElementById('bacboard-display');
    if (state.action === 'disconnect') {
        displayDiv.innerHTML = `<div class="part-display"><strong>Selecting ${terminalType} part to disconnect</strong></div>`;
    } else {
        const prevType = Object.keys(connectionChain).find(key => connectionChain[key] === terminalType) || 'previous';
        displayDiv.innerHTML = `<div class="part-display">${prevType} not scanned - Direct ${terminalType} selection</div>`;
    }
}

// Handle scanned/entered part
async function handlePartScanned(partInfo) {
    if (state.action === 'connect') {
        handleConnectMode(partInfo);
    } else {
        handleDisconnectMode(partInfo);
    }
}

function handleConnectMode(partInfo) {
    // The server applied the connection rules when it validated the part
    // (see validateRequest), so a part that gets here may be used.
    const statusDiv = entryStatus();

    if (state.firstPart) {
        state.secondPart = partInfo;
        showStatus(statusDiv, 'success', `Part ${partInfo.part_number} found in database`);
        setTimeout(showConfirmation, 1000);
        return;
    }

    state.firstPart = partInfo;
    const feeders = (partInfo.existing_connections || []).filter(conn => conn.connected_to === partInfo.part_number);
    if (feeders.length > 0) {
        showStatus(statusDiv, 'info',
            `ℹ️ Part ${partInfo.part_number} has existing connections:<br>` +
            feeders.map(conn => `• Connected from: ${conn.part_number}<br>`).join(''));
    } else {
        showStatus(statusDiv, 'success', `Part ${partInfo.part_number} found in database`);
    }

    // The next part would be a SNAP input. Which input a backboard uses is
    // fixed by its grid position, so go to the Connect Backboard screens
    // instead of picking a port by hand.
    if (connectionChain[partInfo.part_type] === terminalType) {
        setTimeout(() => {
            state.action = 'backboard';
            updateGuideDisplay();
            const titleEl = document.getElementById('workflow-title');
            if (titleEl) titleEl.textContent = 'Connect Backboard';
            backboardStart(partInfo);
        }, 1500);
        return;
    }

    entryLater(rearmEntry, 3000);
}

async function handleDisconnectMode(partInfo) {
    state.firstPart = partInfo;
    const statusDiv = entryStatus();
    showStatus(statusDiv, 'success', `Part ${partInfo.part_number} found in database`);

    // Nothing to disconnect, or the lookup failed: say so and wait for another part.
    const refuse = (text) => {
        state.firstPart = null;
        showStatus(statusDiv, 'error', text);
        if (state.method === 'barcode') {
            const input = document.getElementById('barcode-input');
            input.value = '';
            input.focus();
        }
    };

    try {
        const response = await fetch('/scanner/api/get-connections', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({part_number: partInfo.part_number})
        });
        const result = await response.json();

        if (!result.success) {
            refuse(`Error: ${result.error}`);
        } else if (result.count === 0) {
            refuse(`Part ${partInfo.part_number} has no active connections to disconnect.`);
        } else {
            state.connections = result.connections;
            setTimeout(showConnectionSelection, 1000);
        }
    } catch (error) {
        refuse(`Error: ${error.message}`);
    }
}

function selectChassis(chassis) {
    state.snapChassis = chassis;

    // Highlight selected button
    document.querySelectorAll('#chassis-buttons button').forEach(btn => {
        btn.classList.remove('button-selected');
    });
    event.target.classList.add('button-selected');

    // Show slot selection
    document.getElementById('slot-selection').classList.remove('hidden');
    document.getElementById('snap-status').innerHTML = `<div class="status-info">Selected Chassis: ${chassis}</div>`;
}

async function selectSlot(slot) {
    state.snapSlot = slot;

    // Highlight selected button
    document.querySelectorAll('#slot-buttons button').forEach(btn => {
        btn.classList.remove('button-selected');
    });
    event.target.classList.add('button-selected');

    const statusDiv = document.getElementById('snap-status');
    statusDiv.innerHTML = `<div class="status-info">⏳ Checking available ports for Chassis ${state.snapChassis}, Slot ${slot}...</div>`;

    // Check which ports are already occupied
    try {
        const response = await fetch('/scanner/api/check-snap-ports', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                chassis: state.snapChassis,
                slot: slot
            })
        });

        const result = await response.json();

        if (result.success) {
            // Show port selection
            document.getElementById('port-selection').classList.remove('hidden');

            const occupiedPorts = result.occupied_ports || {};
            const isDisconnectMode = state.action === 'disconnect';

            // Reset all buttons first
            document.querySelectorAll('#port-buttons button').forEach(btn => {
                btn.style.opacity = '1';
                btn.style.cursor = 'pointer';
                btn.classList.remove('button-selected');
                btn.classList.remove('port-occupied');
                btn.classList.remove('port-available');
                btn.classList.remove('port-connected');
                btn.title = '';
                btn.removeAttribute('data-occupied');
                btn.removeAttribute('data-port');
            });

            if (isDisconnectMode) {
                // In disconnect mode: grey out UNOCCUPIED ports, allow occupied ports
                const occupiedPortNums = Object.keys(occupiedPorts);

                document.querySelectorAll('#port-buttons button').forEach(btn => {
                    const portNum = btn.getAttribute('onclick').match(/\d+/)[0];

                    if (occupiedPortNums.includes(portNum)) {
                        // Port is occupied - make it selectable (DO NOT add port-occupied class)
                        const portInfo = occupiedPorts[portNum];
                        btn.classList.add('port-connected');  // Use different class for disconnect mode
                        btn.title = `Connected to ${portInfo.connected_to} - Click to disconnect`;
                        btn.setAttribute('data-occupied', portInfo.connected_to);
                        btn.setAttribute('data-port', portNum);
                    } else {
                        // Port is free - grey it out
                        btn.style.opacity = '0.4';
                        btn.style.cursor = 'not-allowed';
                        btn.classList.add('port-available');
                        btn.title = 'No connection to disconnect';
                    }
                });

                const occupiedCount = occupiedPortNums.length;
                if (occupiedCount > 0) {
                    let portDetails = occupiedPortNums.map(portNum => {
                        return `Port ${portNum}: ${occupiedPorts[portNum].connected_to}`;
                    }).join('<br>');
                    statusDiv.innerHTML = `<div class="status-info">Selected: Chassis ${state.snapChassis}, Slot ${slot}<br><small>${occupiedCount} port(s) connected (select to disconnect):</small><br><small>${portDetails}</small></div>`;
                } else {
                    statusDiv.innerHTML = `<div class="status-info">Selected: Chassis ${state.snapChassis}, Slot ${slot}<br><small>No ports connected</small></div>`;
                }
            } else {
                // In connect mode: grey out OCCUPIED ports, allow free ports
                Object.keys(occupiedPorts).forEach(portNum => {
                    const portInfo = occupiedPorts[portNum];
                    const portButton = document.querySelector(`#port-buttons button[onclick="selectPort(${portNum})"]`);
                    if (portButton) {
                        portButton.style.opacity = '0.4';
                        portButton.style.cursor = 'not-allowed';
                        portButton.classList.add('port-occupied');
                        portButton.title = `Port already connected to ${portInfo.connected_to}`;
                        portButton.setAttribute('data-occupied', portInfo.connected_to);
                        portButton.setAttribute('data-port', portNum);
                    }
                });

                const occupiedCount = Object.keys(occupiedPorts).length;
                if (occupiedCount > 0) {
                    let portDetails = Object.keys(occupiedPorts).map(portNum => {
                        return `Port ${portNum}: ${occupiedPorts[portNum].connected_to}`;
                    }).join('<br>');
                    statusDiv.innerHTML = `<div class="status-info">Selected: Chassis ${state.snapChassis}, Slot ${slot}<br><small>${occupiedCount} port(s) already connected:</small><br><small>${portDetails}</small></div>`;
                } else {
                    statusDiv.innerHTML = `<div class="status-info">Selected: Chassis ${state.snapChassis}, Slot ${slot}<br><small>All ports available</small></div>`;
                }
            }
        } else {
            statusDiv.innerHTML = `<div class="status-error">${result.error}</div>`;
        }
    } catch (error) {
        statusDiv.innerHTML = `<div class="status-error">Error checking ports: ${error.message}</div>`;
    }
}

async function selectPort(port) {
    const statusDiv = document.getElementById('snap-status');
    const clickedButton = event.target;
    const isDisconnectMode = state.action === 'disconnect';


    // In disconnect mode, only allow occupied ports
    // In connect mode, only allow available ports
    if (isDisconnectMode) {
        // Disconnect mode: check if port is available (greyed out)
        if (clickedButton.classList.contains('port-available')) {
            statusDiv.innerHTML = `<div class="status-error">Port ${port} has no connection to disconnect</div>`;
            setTimeout(() => {
                statusDiv.innerHTML = `<div class="status-info">Selected: Chassis ${state.snapChassis}, Slot ${state.snapSlot}<br><small>Please select a connected port</small></div>`;
            }, 3000);
            return;
        }
    } else {
        // Connect mode: check if port is occupied (greyed out)
        if (clickedButton.classList.contains('port-occupied')) {
            const connectedTo = clickedButton.getAttribute('data-occupied');
            const portNum = clickedButton.getAttribute('data-port');
            statusDiv.innerHTML = `<div class="status-error">Port ${portNum} already connected to ${connectedTo}</div>`;
            setTimeout(() => {
                statusDiv.innerHTML = `<div class="status-info">Selected: Chassis ${state.snapChassis}, Slot ${state.snapSlot}<br><small>Please select an available port</small></div>`;
            }, 3000);
            return;
        }
    }

    state.snapPort = port;

    // Highlight selected button
    document.querySelectorAll('#port-buttons button').forEach(btn => {
        btn.classList.remove('button-selected');
    });
    clickedButton.classList.add('button-selected');

    statusDiv.innerHTML = `<div class="status-info">⏳ Formatting SNAP part: ${state.snapChassis}${state.snapSlot}${String(port).padStart(2, '0')}...</div>`;

    try {
        // Format SNAP part
        const response = await fetch('/scanner/api/format-snap', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                chassis: state.snapChassis,
                slot: state.snapSlot,
                port: port,
                action: state.action  // Pass the current action (connect/disconnect)
            })
        });

        const result = await response.json();

        if (result.success) {
            // In disconnect mode, show what's connected and provide disconnect button
            if (state.action === 'disconnect' && result.connected_to) {
                statusDiv.innerHTML = `
                    <div class="status-success">
                        <div style="margin-bottom: 15px;">
                            <strong>${result.snap_part}</strong> is connected to:
                        </div>
                        <button id="disconnect-snap-btn" class="btn btn-danger btn-lg" style="width: 100%; padding: 15px; font-size: 18px;">
                            Disconnect from ${result.connected_to}
                        </button>
                    </div>`;

                // Add event listener to the button (safer than inline onclick)
                setTimeout(() => {
                    const disconnectBtn = document.getElementById('disconnect-snap-btn');
                    if (disconnectBtn) {
                        disconnectBtn.addEventListener('click', async function(e) {
                            await confirmDisconnection(result.snap_part, result.connected_to, e);
                        });
                    }
                }, 0);
            } else {
                // Connect mode: proceed as normal
                statusDiv.innerHTML = `<div class="status-success">SNAP Part: ${result.snap_part}</div>`;

                // Set as second part
                state.secondPart = {
                    part_number: result.snap_part,
                    part_type: result.part_type,
                    polarization: result.polarization,
                    existing_connections: []
                };

                setTimeout(() => {
                    showConfirmation();
                }, 1000);
            }
        } else {
            statusDiv.innerHTML = `<div class="status-error">${result.error}</div>`;
        }
    } catch (error) {
        statusDiv.innerHTML = `<div class="status-error">Error: ${error.message}</div>`;
    }
}

async function confirmDisconnection(snapPart, connectedTo, evt) {
    const statusDiv = document.getElementById('snap-status');

    // Disable the button immediately to prevent double-clicks
    const clickedButton = evt.target;
    clickedButton.disabled = true;
    clickedButton.style.opacity = '0.5';
    clickedButton.style.cursor = 'not-allowed';
    clickedButton.textContent = '⏳ Processing...';

    // Show processing message
    statusDiv.innerHTML = '<div class="status-info">⏳ Recording disconnection...</div>';

    try {
        // The server looks the connection up and records the disconnect
        // in the direction the connection was recorded.
        const snapType = 'SNAP';
        const connectedType = getPartTypeFromNumber(connectedTo);
        const response = await fetch('/scanner/api/record-disconnection', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({part_number: connectedTo, connected_to: snapPart})
        });

        const result = await response.json();


        if (result.success) {
            // Show success and navigate to result page
            state.secondPart = {
                part_number: connectedTo,
                part_type: connectedType,
                polarization: 'N/A'
            };
            state.firstPart = {
                part_number: snapPart,
                part_type: snapType,
                polarization: 'N/A'
            };

            // Hide SNAP selection and show result
            document.getElementById('step-snap-selection').classList.add('hidden');
            document.getElementById('result-message').innerHTML = `
                <div class="status-success status-message">
                    Successfully disconnected ${snapPart} from ${connectedTo}
                </div>`;
            document.getElementById('continue-action-text').textContent = 'Disconnecting';
            goToStep('result');
        } else {
            statusDiv.innerHTML = `<div class="status-error">${result.error}</div>`;
            // Re-enable button on error
            clickedButton.disabled = false;
            clickedButton.style.opacity = '1';
            clickedButton.style.cursor = 'pointer';
        }
    } catch (error) {
        console.error('Disconnection error:', error);
        statusDiv.innerHTML = `<div class="status-error">Error: ${error.message}</div>`;
        // Re-enable button on error
        clickedButton.disabled = false;
        clickedButton.style.opacity = '1';
        clickedButton.style.cursor = 'pointer';
    }
}

async function fetchPartHistory() {
    const partInput = document.getElementById('history-part-input');
    const partNumber = partInput.value.trim().toUpperCase();

    if (!partNumber) {
        document.getElementById('history-results').innerHTML = '<div class="status-error">Please enter a part number</div>';
        return;
    }

    fetchPartHistoryByNumber(partNumber);
}

// Allow Enter key to trigger history fetch
document.addEventListener('DOMContentLoaded', function() {
    const historyInput = document.getElementById('history-part-input');
    if (historyInput) {
        historyInput.addEventListener('keypress', function(e) {
            if (e.key === 'Enter') {
                fetchPartHistory();
            }
        });
    }
});

// ============================================================================
// REPLACE PART FUNCTIONS
// ============================================================================

function selectReplaceInputMethod(method) {
    state.replaceMethod = method;
    state.replaceOldPart = null;
    state.replaceNewPart = null;
    state.replaceAllConnections = [];

    // The new part is asked for once the old one has been accepted
    document.getElementById(`replace-new-${method}-section`).style.display = 'none';
    document.getElementById(`replace-new-${method}-entry`).innerHTML = '';

    mountPartEntry(`replace-old-${method}`, {
        mode: method,
        types: entryTypes,
        label: method === 'barcode' ? 'Scan or Type Old Part Number:' : 'Enter Old Part Number:',
        submitLabel: 'Validate Old Part',
        onPart: processReplaceOldPart
    });
    goToStep(`replace-${method}`);
}

async function processReplaceOldPart(partNumber, entry) {
    entry.status('info', '⏳ Validating old part...');

    try {
        const result = await postJson('/scanner/api/validate-part', {part_number: partNumber});
        if (!result.success) {
            entry.status('error', result.error);
            return;
        }

        const connectionsResult = await postJson('/scanner/api/get-connections', {part_number: partNumber});
        if (!connectionsResult.success) {
            entry.status('error', connectionsResult.error);
            return;
        }
        if (connectionsResult.count === 0) {
            entry.status('error', `Part ${partNumber} has no connections. Cannot replace a standalone part.`);
            return;
        }

        // Store the old part and ALL its connections (incoming and outgoing)
        state.replaceOldPart = {
            part_number: result.part_number,
            part_type: result.part_type,
            polarization: result.polarization
        };
        state.replaceAllConnections = connectionsResult.connections;

        const connectionList = state.replaceAllConnections
            .map(conn => `• ${conn.part_number} → ${conn.connected_to}`).join('<br>');
        entry.status('success', `
            <p><strong>${partNumber}</strong> has ${connectionsResult.count} connection(s):</p>
            <div style="margin: 10px 0; padding: 10px; background-color: rgba(0,0,0,0.05); border-radius: 4px; font-size: 14px;">
                ${connectionList}
            </div>`);

        // Now ask for the new part: same type and polarization as the old one
        const method = state.replaceMethod;
        document.getElementById(`replace-new-${method}-section`).style.display = 'block';
        document.getElementById(`replace-old-${method}-display`).textContent = partNumber;
        mountPartEntry(`replace-new-${method}`, {
            mode: method,
            fixedType: result.part_type,
            fixedPol: result.polarization,
            label: method === 'barcode' ? 'Scan or Type New Part Number:' : 'Enter New Part Number:',
            submitLabel: 'Validate New Part',
            onPart: processReplaceNewPart
        });
    } catch (error) {
        entry.status('error', `Error: ${error.message}`);
    }
}

async function processReplaceNewPart(partNumber, entry) {
    entry.status('info', '⏳ Validating new part...');
    const oldPart = state.replaceOldPart;

    try {
        const result = await postJson('/scanner/api/validate-part', {part_number: partNumber});

        // The server checks all of this again when the replacement is recorded;
        // saying it here saves a trip to the confirmation screen.
        let problem = null;
        if (!result.success) {
            problem = result.error;
        } else if (result.part_number === oldPart.part_number) {
            problem = 'New part must be different from old part';
        } else if (result.part_type !== oldPart.part_type) {
            problem = `New part must be same type (${oldPart.part_type}) as old part`;
        } else if (result.polarization !== oldPart.polarization) {
            problem = `New part must have same polarization (P${oldPart.polarization})`;
        } else if ((result.existing_connections || []).some(c => c.part_number === partNumber)) {
            problem = `${partNumber} is already connected to a part. Cannot use as replacement.`;
        }
        if (problem) {
            entry.status('error', problem);
            return;
        }

        state.replaceNewPart = {
            part_number: result.part_number,
            part_type: result.part_type,
            polarization: result.polarization
        };
        showReplaceConfirmation();
    } catch (error) {
        entry.status('error', `Error: ${error.message}`);
    }
}

function showReplaceConfirmation() {
    showReplaceConfirmationScreen();
}

// A backboard keeps its place: same long coax, same jumper cable, same
// SNAP input. Say so, and refuse if the SNAP input is the wrong
// polarization for it (old cabling that has to be redone instead).
function showReplaceBackboardReminder() {
    const box = document.getElementById('replace-backboard-reminder');
    const confirmBtn = document.getElementById('replace-confirm-btn');
    box.classList.add('hidden');
    box.innerHTML = '';
    confirmBtn.disabled = false;
    if (state.replaceOldPart.part_type !== 'BACBOARD') return;

    const oldPart = state.replaceOldPart.part_number;
    const newPart = state.replaceNewPart.part_number;
    const coaxConn = state.replaceAllConnections.find(c => c.connected_to === oldPart);
    const snapConn = state.replaceAllConnections.find(c => c.part_number === oldPart && c.connected_to.startsWith('SNAP'));

    const lines = [];
    lines.push(coaxConn
        ? `Long coax: <strong>${coaxConn.part_number}</strong>`
        : 'Long coax: <em>none recorded</em>');
    let problem = '';
    if (snapConn) {
        const snap = snapConn.connected_to;
        const port = parseInt(snap.slice(6), 10);
        const jumper = snapConn.jumper;
        lines.push(jumper
            ? `Jumper cable: <strong>${jumper.backboard_end}</strong> → <strong>${jumper.snap_end}</strong> (${jumper.length_in} in)`
            : 'Jumper cable: <em>none defined for this SNAP input</em>');
        lines.push(`SNAP input: <strong>chassis ${snap[4]}, slot ${snap[5]}, input ${port + 1}</strong> (ADC ${port}, ${snap})`);
        const inputPol = port % 2 + 1;
        if (String(inputPol) !== String(state.replaceNewPart.polarization).replace('P', '')) {
            problem = `${snap} is a P${inputPol} input, but these backboards are P${String(state.replaceNewPart.polarization).replace('P', '')}. This is old cabling that breaks the A / B rule, so it cannot be carried over. Use <strong>Connect Parts</strong> and scan ${newPart} to put it on its proper input.`;
        }
    } else {
        lines.push('SNAP input: <em>none recorded</em>');
    }

    box.innerHTML = `
        <div style="background-color: #fff3cd; padding: 15px; border-radius: 5px; border-left: 4px solid #f57c00; color: #333;">
            <strong style="color: #e65100;">Reminder: only the backboard changes</strong>
            <p style="margin: 8px 0;"><strong>${newPart}</strong> goes exactly where <strong>${oldPart}</strong> was. Plug the same cables back in:</p>
            <div style="font-size: 15px; line-height: 1.7;">${lines.join('<br>')}</div>
        </div>
        ${problem ? `<div class="status-error" style="margin-top: 10px;">${problem}</div>` : ''}`;
    box.classList.remove('hidden');
    if (problem) confirmBtn.disabled = true;
}

function showReplaceConfirmationScreen() {
    function inferType(partNumber, explicitType) {
        if (explicitType) {
            return explicitType;
        }
        if (!partNumber) {
            return 'Unknown';
        }
        const prefixEntry = Object.entries(partPrefixes).find(([, prefix]) => partNumber.startsWith(prefix));
        return prefixEntry ? prefixEntry[0] : 'Unknown';
    }

    // Display old part with current connections
    const oldDisplay = document.getElementById('replace-old-part-confirm');
    oldDisplay.innerHTML = `
        <p><strong>Part Number:</strong> <span style="color: #d32f2f; font-weight: bold;">${state.replaceOldPart.part_number}</span></p>
        <p><strong>Type:</strong> ${state.replaceOldPart.part_type}</p>
        <p><strong>Polarization:</strong> ${state.replaceOldPart.polarization}</p>
    `;

    // Build detailed connection list for OLD part (showing what will be disconnected)
    const connectionList = state.replaceAllConnections.map(conn => {
        // Determine if this is an outgoing connection FROM the old part
        const isOutgoing = conn.part_number === state.replaceOldPart.part_number;

        if (isOutgoing) {
            // Old part → Something else
            const targetType = inferType(conn.connected_to, conn.connected_to_type);
            return `• Outgoing: <span style="color: #d32f2f;">${conn.part_number}</span> → ${conn.connected_to} (${targetType})`;
        } else {
            // Something else → Old part
            const sourceType = inferType(conn.part_number, conn.part_type);
            return `• Incoming: ${conn.part_number} (${sourceType}) → <span style="color: #d32f2f;">${conn.connected_to}</span>`;
        }
    }).join('<br>');

    const connectionInfo = `<strong>All Connections (${state.replaceAllConnections.length}):</strong><br><div style="margin-top: 8px; font-size: 14px;">${connectionList}</div>`;

    document.getElementById('replace-old-connections-info').innerHTML = connectionInfo;

    // Display NEW part with connections that will be created
    const newDisplay = document.getElementById('replace-new-part-confirm');
    const newConnectionList = state.replaceAllConnections.map(conn => {
        // Determine if this connection was outgoing FROM the old part
        const isOutgoingFromOld = conn.part_number === state.replaceOldPart.part_number;

        // Initialize with connection partners (not the old part)
        let source = conn.part_number;
        let target = conn.connected_to;
        let sourceType = inferType(conn.part_number, conn.part_type);
        let targetType = inferType(conn.connected_to, conn.connected_to_type);

        // Replace old part with NEW part in the appropriate position
        if (isOutgoingFromOld) {
            // Was: OLD → target, Now: NEW → target
            source = state.replaceNewPart.part_number;
            sourceType = state.replaceNewPart.part_type;
        } else {
            // Was: source → OLD, Now: source → NEW
            target = state.replaceNewPart.part_number;
            targetType = state.replaceNewPart.part_type;
        }

        // Format the connection display with NEW part highlighted
        if (isOutgoingFromOld) {
            return `• Outgoing: <span style="color: #2e7d32; font-weight: bold;">${source}</span> → ${target} (${targetType})`;
        }

        return `• Incoming: ${source} (${sourceType}) → <span style="color: #2e7d32; font-weight: bold;">${target}</span>`;
    }).join('<br>');

    newDisplay.innerHTML = `
        <p><strong>Part Number:</strong> <span style="color: #2e7d32; font-weight: bold;">${state.replaceNewPart.part_number}</span></p>
        <p><strong>Type:</strong> ${state.replaceNewPart.part_type}</p>
        <p><strong>Polarization:</strong> ${state.replaceNewPart.polarization}</p>
        <p style="margin-top: 10px; font-size: 14px; color: #0066cc;"><strong>New Connections (${state.replaceAllConnections.length}):</strong></p>
        <div style="margin-top: 8px; font-size: 14px;">${newConnectionList}</div>
    `;

    // Populate note preview with part numbers
    document.getElementById('note-old-part-preview').textContent = state.replaceOldPart.part_number;
    document.getElementById('note-new-part-preview').textContent = state.replaceNewPart.part_number;

    showReplaceBackboardReminder();
    goToStep('replace-confirm');
}

async function confirmReplacement() {
    const button = event.target;
    button.disabled = true;
    button.textContent = '⏳ Processing...';

    const resultsDiv = document.getElementById('replace-results');
    resultsDiv.innerHTML = '<div class="status-info">Processing replacement...</div>';
    const noteInput = document.getElementById('replace-note-input');

    try {
        // One request: the server disconnects the old part and connects
        // the new one together, so nothing is ever left half moved.
        const response = await fetch('/scanner/api/replace-part', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                old_part: state.replaceOldPart.part_number,
                new_part: state.replaceNewPart.part_number,
                note: noteInput ? noteInput.value.trim() : ''
            })
        });
        const result = await response.json();

        if (result.success) {
            const details = result.transferred.map(c => `✓ ${c.part_number} ↔ ${c.connected_to}`);
            result.notes_added.forEach(p => details.push(`📝 Note added to ${p}`));
            if (result.note_failed) details.push('⚠️ The replacement was recorded, but a note could not be added');
            resultsDiv.innerHTML = `
                <div class="status-success">
                    <h3>✓ Replacement Successful</h3>
                    <p><strong>${result.old_part}</strong> has been replaced with <strong>${result.new_part}</strong></p>
                    <p style="margin-top: 15px;"><strong>${result.transferred.length} connection(s) transferred:</strong></p>
                    <div style="margin: 10px 0; padding: 10px; background-color: rgba(0,0,0,0.05); border-radius: 4px; font-size: 14px;">
                        ${details.join('<br>')}
                    </div>
                </div>`;
        } else {
            resultsDiv.innerHTML = `
                <div class="status-error">
                    <h3>Replacement not made</h3>
                    <p>${result.error}</p>
                    <p>No connections were changed.</p>
                </div>`;
        }
        goToStep('replace-result');
    } catch (error) {
        resultsDiv.innerHTML = `<div class="status-error">Error: ${error.message}<br>Check the part's history before trying again.</div>`;
        goToStep('replace-result');
    } finally {
        button.disabled = false;
        button.textContent = 'Confirm Replacement';
        if (noteInput) noteInput.value = '';
    }
}

function cancelReplacement() {
    state.replaceOldPart = null;
    state.replaceNewPart = null;
    state.replaceConnectedPart = null;
    state.replaceAllConnections = [];

    const noteInput = document.getElementById('replace-note-input');
    if (noteInput) {
        noteInput.value = '';
    }

    goToStep('replace-method');
}

function selectHistoryMethod(method) {
    // Hide all input methods
    document.getElementById('history-method-selection').classList.add('hidden');
    document.getElementById('history-text-input').classList.add('hidden');
    document.getElementById('history-interactive-input').classList.add('hidden');

    if (method === 'choose') {
        // Show method selection
        document.getElementById('history-method-selection').classList.remove('hidden');
        document.getElementById('history-results').innerHTML = '';
    } else if (method === 'text') {
        // Show text input
        document.getElementById('history-text-input').classList.remove('hidden');
        document.getElementById('history-part-input').focus();
    } else if (method === 'interactive') {
        // Show interactive builder
        document.getElementById('history-interactive-input').classList.remove('hidden');

        // Generate part type buttons
        const buttonsDiv = document.getElementById('history-part-type-buttons');
        buttonsDiv.innerHTML = '';

        partTypes.forEach(partType => {
            if (partType !== 'SNAP') {
                const btn = document.createElement('button');
                btn.textContent = partType;
                btn.onclick = () => selectPartTypeForHistory(partType);
                btn.style.padding = '15px';
                btn.style.fontSize = '16px';
                buttonsDiv.appendChild(btn);
            }
        });
    }
}

let selectedHistoryPartType = null;
let selectedHistoryAbbrev = null;
let selectedHistoryPolarization = '1'; // Default to polarization 1

// Map part types to their abbreviations
const partTypeAbbrev = {
    'ANTENNA': 'ANT',
    'LNA': 'LNA',
    'COAXSHORT': 'CXS',
    'COAXLONG': 'CXL',
    'BACBOARD': 'BAC'
};

function selectPartTypeForHistory(partType) {
    selectedHistoryPartType = partType;
    selectedHistoryAbbrev = partTypeAbbrev[partType];
    selectedHistoryPolarization = '1'; // Reset to default

    // Highlight selected button
    const buttons = document.querySelectorAll('#history-part-type-buttons button');
    buttons.forEach(btn => {
        btn.style.backgroundColor = '';
        btn.style.color = '';
    });
    event.target.style.backgroundColor = '#007bff';
    event.target.style.color = 'white';

    // Show the form
    document.getElementById('history-interactive-form').classList.remove('hidden');
    document.getElementById('history-selected-type').textContent = partType;

    // Highlight default polarization
    selectHistoryPolarization('1');

    // Add event listener for live preview on number input
    const numberInput = document.getElementById('history-number');
    numberInput.value = ''; // Clear previous value
    numberInput.removeEventListener('input', updateHistoryPreview);
    numberInput.addEventListener('input', updateHistoryPreview);

    // Update preview
    updateHistoryPreview();
}

function selectHistoryPolarization(pol) {
    selectedHistoryPolarization = pol;

    // Highlight selected button
    document.getElementById('history-pol-1').style.backgroundColor = pol === '1' ? '#007bff' : '';
    document.getElementById('history-pol-1').style.color = pol === '1' ? 'white' : '';
    document.getElementById('history-pol-2').style.backgroundColor = pol === '2' ? '#007bff' : '';
    document.getElementById('history-pol-2').style.color = pol === '2' ? 'white' : '';

    // Update preview
    updateHistoryPreview();
}

function updateHistoryPreview() {
    if (!selectedHistoryAbbrev) return;

    const numberInput = document.getElementById('history-number').value;
    const number = numberInput ? numberInput.padStart(5, '0') : '?????';

    const preview = `${selectedHistoryAbbrev}${number}P${selectedHistoryPolarization}`;
    document.getElementById('history-part-preview').textContent = preview;
}

function fetchPartHistoryFromBuilder() {
    if (!selectedHistoryAbbrev) {
        document.getElementById('history-results').innerHTML = 
            '<div class="status-error">Please select a part type first</div>';
        return;
    }

    const numberInput = document.getElementById('history-number').value.trim();

    if (!numberInput) {
        document.getElementById('history-results').innerHTML = 
            '<div class="status-error">Please enter a part number</div>';
        return;
    }

    // Pad the number to 5 digits
    const number = numberInput.padStart(5, '0');

    // Build the part number using selected polarization
    const partNumber = `${selectedHistoryAbbrev}${number}P${selectedHistoryPolarization}`;

    // Set it in the text input field (for consistency)
    document.getElementById('history-part-input').value = partNumber;

    // Fetch history
    fetchPartHistoryByNumber(partNumber);
}

// Bench test of an LNA or backboard: the values at 444 MHz, the S-parameter
// plot and the link to the .s2p file, all on the commissioning site. The
// plot is shown by pointing the image at the site; nothing is copied here.
function benchTestHtml(test) {
    if (!test) return '';   // not a bench-tested part type
    let body;
    if (!test.tested) {
        body = '<p class="history-no-data">No bench-test data on the commissioning site for this part</p>';
    } else {
        const values = [
            ['Current draw', test.current_draw_ma, 'mA'],
            ['S11', test.s11_db, 'dB'], ['S21', test.s21_db, 'dB'],
            ['S12', test.s12_db, 'dB'], ['S22', test.s22_db, 'dB']
        ].filter(v => v[1] !== null && v[1] !== undefined)
            .map(v => `<span class="bench-value"><small>${v[0]}</small> <strong>${v[1]} ${v[2]}</strong></span>`).join('');
        body = `
            <div class="bench-values">${values}</div>
            <p class="bench-caption">S-parameters at 444 MHz${test.measured_at ? ', tested ' + test.measured_at.slice(0, 10) : ''}</p>
            <a href="${test.plot_url}" target="_blank" rel="noopener">
                <img class="bench-plot" src="${test.plot_url}" alt="S-parameter plot of ${test.part_number}"
                     onerror="this.parentElement.outerHTML='<p class=&quot;history-no-data&quot;>No plot on the commissioning site for this part</p>'">
            </a>
            <p class="bench-links">
                <a href="${test.s2p_url}" target="_blank" rel="noopener">Touchstone file (.s2p)</a> ·
                <a href="${test.plot_url}" target="_blank" rel="noopener">Open plot</a>
            </p>`;
    }
    return `
        <div class="history-notes-container">
            <h4 class="history-section-title">Bench Test</h4>
            ${body}
        </div>`;
}

async function fetchPartHistoryByNumber(partNumber) {
    const resultsDiv = document.getElementById('history-results');
    resultsDiv.innerHTML = '<div class="status-info">⏳ Loading history...</div>';

    try {
        const response = await fetch('/scanner/api/part-history', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ part_number: partNumber })
        });

        const result = await response.json();

        if (result.success) {
            let outputHTML = `<div class="status-success"><h3>History for ${result.part_number}</h3>`;

            // Display connection history
            if (result.history && result.history.length > 0) {
                outputHTML += `
                    <div style="margin-bottom: 20px;">
                        <h4 class="history-section-title">Connection History (${result.history.length} record(s))</h4>
                        <div class="history-table-wrap">
                        <table class="history-table">
                            <thead>
                                <tr>
                                    <th>Connected Part</th>
                                    <th>Timestamp</th>
                                    <th>Action</th>
                                    <th class="history-by">By</th>
                                </tr>
                            </thead>
                            <tbody>`;

                result.history.forEach(record => {
                    const otherPart = record.part_number === partNumber ? record.connected_to : record.part_number;
                    const otherPartType = record.part_number === partNumber ? record.connected_to_type : record.part_type;

                    const statusText = record.status === 'connected' ? 'Connected' : 'Disconnected';
                    const rowClass = record.status === 'connected' ? 'history-row-connected' : 'history-row-disconnected';

                    outputHTML += `
                        <tr class="${rowClass}">
                            <td><strong>${otherPart}</strong><br><small>${otherPartType}</small></td>
                            <td><small>${record.timestamp}</small>${record.scanned_by ? `<small class="history-by-inline"><br>by ${record.scanned_by}</small>` : ''}</td>
                            <td style="text-align: center;">${statusText}</td>
                            <td class="history-by" style="text-align: center;"><small>${record.scanned_by || '—'}</small></td>
                        </tr>`;
                });

                outputHTML += `
                            </tbody>
                        </table>
                        </div>
                    </div>`;
            } else {
                outputHTML += `<p class="history-no-data">ℹ️ No connection history found</p>`;
            }

            outputHTML += benchTestHtml(result.bench_test);

            // Display notes section
            if (result.notes && result.notes.length > 0) {
                outputHTML += `
                    <div class="history-notes-container">
                        <h4 class="history-section-title">Part Notes (${result.notes.length} note(s))</h4>`;

                result.notes.forEach(note => {
                    outputHTML += `
                        <div class="history-note-item">
                            <div class="history-note-timestamp"><strong>${note.timestamp}</strong>${note.author ? ' · ' + note.author : ''}</div>
                            <div class="history-note-text">${note.note}</div>
                        </div>`;
                });

                outputHTML += `
                    </div>`;
            } else {
                outputHTML += `
                    <div class="history-notes-container">
                        <h4 class="history-section-title">Part Notes</h4>
                        <p class="history-no-data">📝 No notes added yet</p>
                    </div>`;
            }

            outputHTML += `</div>`;
            resultsDiv.innerHTML = outputHTML;
        } else {
            resultsDiv.innerHTML = `<div class="status-error">${result.error}</div>`;
        }
    } catch (error) {
        resultsDiv.innerHTML = `<div class="status-error">Error: ${error.message}</div>`;
    }
}

// ============================================================================
// REMOVE PART FUNCTIONS
// ============================================================================

// === REMOVE PART FUNCTIONS ===

function selectRemoveInputMethod(method) {
    const entry = mountPartEntry(`remove-${method}`, {
        mode: method,
        types: entryTypes,
        submitLabel: 'Remove Part',
        onPart: processRemovePart
    });
    if (method === 'barcode') entry.status('info', 'Scan or type part number to remove');
    goToStep(`remove-${method}`);
}

async function processRemovePart(partNumber, entry) {
    entry.status('info', '⏳ Validating part...');

    try {
        const validateResult = await postJson('/scanner/api/validate-part', {part_number: partNumber});
        if (!validateResult.success) {
            entry.status('error', validateResult.error);
            return;
        }

        const connectionsResult = await postJson('/scanner/api/get-connections', {part_number: partNumber});
        if (!connectionsResult.success) {
            entry.status('error', connectionsResult.error);
            return;
        }

        // Store part and connections for confirmation
        state.removePart = {
            part_number: validateResult.part_number,
            part_type: validateResult.part_type,
            polarization: validateResult.polarization
        };
        state.removeConnections = connectionsResult.connections || [];

        showRemoveConfirmation();
    } catch (error) {
        entry.status('error', `Error: ${error.message}`);
    }
}

function showRemoveConfirmation() {
    // If no connections, skip confirmation and go straight to results
    if (state.removeConnections.length === 0) {
        const resultsDiv = document.getElementById('remove-results');
        resultsDiv.innerHTML = `
            <div class="status-info">
                <h3>ℹ️ No Action Needed</h3>
                <p><strong>${state.removePart.part_number}</strong> has no active connections.</p>
                <p>No database changes were made.</p>
            </div>`;
        goToStep('remove-result');
        return;
    }

    // Display part info
    const displayDiv = document.getElementById('remove-part-display');
    displayDiv.innerHTML = `
        <h3>Part to Remove:</h3>
        <p><strong>Part Number:</strong> ${state.removePart.part_number}</p>
        <p><strong>Type:</strong> ${state.removePart.part_type}</p>
        <p><strong>Polarization:</strong> ${state.removePart.polarization || 'N/A'}</p>
    `;

    // Display connections with warning
    const connectionsDiv = document.getElementById('remove-connections-display');
    let html = `
        <div class="status-info" style="background-color: #fff3cd; border-color: #ffc107;">
            <h3>Warning</h3>
            <p><strong>${state.removeConnections.length} connection(s) will be disconnected:</strong></p>
            <ul style="text-align: left; margin: 10px 20px;">`;

    state.removeConnections.forEach(conn => {
        if (conn.part_number === state.removePart.part_number) {
            html += `<li>${conn.part_number} → ${conn.connected_to} (${conn.connected_to_type})</li>`;
        } else {
            // Backward connection - infer part type from part number
            const otherPartType = getPartTypeFromNumber(conn.part_number);
            html += `<li>${conn.part_number} (${otherPartType}) → ${conn.connected_to}</li>`;
        }
    });

    html += `</ul></div>`;
    connectionsDiv.innerHTML = html;

    // Reset the confirm button to its initial state
    const confirmButton = document.getElementById('confirm-remove-btn');
    confirmButton.disabled = false;
    confirmButton.textContent = 'Confirm Removal';

    goToStep('remove-confirm');
}

function cancelRemoval() {
    state.removePart = null;
    state.removeConnections = [];
    goToStep('remove-method');
}

async function confirmRemovePart() {
    const button = document.getElementById('confirm-remove-btn');
    button.disabled = true;
    button.textContent = '⏳ Processing...';

    const resultsDiv = document.getElementById('remove-results');

    try {
        if (state.removeConnections.length === 0) {
            // No connections to disconnect
            resultsDiv.innerHTML = `
                <div class="status-success">
                    <h3>Removal Complete</h3>
                    <p><strong>${state.removePart.part_number}</strong> had no active connections.</p>
                </div>`;
            goToStep('remove-result');
            return;
        }

        // One request: the server disconnects everything together,
        // so the part is never left partly removed.
        const response = await fetch('/scanner/api/remove-part', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({part_number: state.removePart.part_number})
        });
        const result = await response.json();

        if (result.success) {
            resultsDiv.innerHTML = `
                <div class="status-success">
                    <h3>Part Removed Successfully</h3>
                    <p><strong>${state.removePart.part_number}</strong> has been removed.</p>
                    <p>Disconnected ${result.disconnected.length} connection(s).</p>
                </div>`;
        } else {
            resultsDiv.innerHTML = `
                <div class="status-error">
                    <h3>Part not removed</h3>
                    <p>${result.error}</p>
                    <p>No connections were changed.</p>
                </div>`;
        }

        goToStep('remove-result');

    } catch (error) {
        resultsDiv.innerHTML = `<div class="status-error">Error: ${error.message}</div>`;
        goToStep('remove-result');
    }
}

function getPartTypeFromNumber(partNumber) {
    if (partNumber.startsWith('SNAP')) return 'SNAP';
    if (partNumber.startsWith('ANT')) return 'ANTENNA';
    if (partNumber.startsWith('LNA')) return 'LNA';
    if (partNumber.startsWith('CXS')) return 'COAXSHORT';
    if (partNumber.startsWith('CXL')) return 'COAXLONG';
    if (partNumber.startsWith('BAC')) return 'BACBOARD';
    return 'UNKNOWN';
}

function cancelSnapSelection() {
    state.snapChassis = null;
    state.snapSlot = null;
    state.snapPort = null;

    // If we came from manual entry (no firstPart yet), go back to manual
    // Otherwise go back to method selection
    if (!state.firstPart) {
        goToStep('manual');
    } else {
        state.firstPart = null;
        goToStep('action');
    }
}

// Show connection selection for disconnect
function showConnectionSelection() {
    const displayDiv = document.getElementById('first-part-display');
    displayDiv.innerHTML = `
        <h3>Part to Disconnect:</h3>
        <p><strong>Part Number:</strong> ${state.firstPart.part_number}</p>
        <p><strong>Type:</strong> ${state.firstPart.part_type}</p>
        <p><strong>Polarization:</strong> ${state.firstPart.polarization}</p>
    `;

    const listDiv = document.getElementById('connection-list-container');
    listDiv.innerHTML = '<h3>Select Connection:</h3>';
    document.getElementById('connection-select-status').innerHTML = '';

    state.connections.forEach((conn) => {
        const div = document.createElement('div');
        div.className = 'connection-item';
        const isSource = conn.part_number === state.firstPart.part_number;
        const other = isSource ? conn.connected_to : conn.part_number;
        const otherType = isSource ? conn.connected_to_type : conn.part_type;
        const source = isSource ? `<strong>${conn.part_number}</strong>` : conn.part_number;
        const target = isSource ? conn.connected_to : `<strong>${conn.connected_to}</strong>`;

        if (conn.connected_to.startsWith('SNAP')) {
            // Backboard -> jumper cable -> SNAP input: one recorded link
            div.innerHTML = `
                <small>Backboard → jumper cable → SNAP</small><br>
                ${source} → ${disconnectJumperText(conn)} → ${target}
                <br><small>${disconnectSnapText(conn.connected_to)} · Scanned: ${conn.scan_time}</small>
            `;
        } else {
            const label = conn.connected_to_type === 'BACBOARD' ? '<small>Long coax → backboard</small><br>' : '';
            div.innerHTML = `
                ${label}${source} → ${target} (${conn.connected_to_type})
                <br><small>Scanned: ${conn.scan_time}</small>
            `;
        }
        div.onclick = () => selectConnection(other, otherType, conn);
        listDiv.appendChild(div);
    });

    goToStep('select-connection');
}

function disconnectJumperText(conn) {
    return conn.jumper
        ? `jumper ${conn.jumper.backboard_end} → ${conn.jumper.snap_end}`
        : 'jumper';
}

function disconnectSnapText(snapPart) {
    const port = parseInt(snapPart.slice(6), 10);
    return `SNAP chassis ${snapPart[4]}, slot ${snapPart[5]}, input ${port + 1} (ADC ${port})`;
}

async function selectConnection(otherPartNumber, otherPartType, conn) {
    state.selectedConnection = conn || null;
    // Get the other part's details
    try {
        const response = await fetch('/scanner/api/validate-part', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({part_number: otherPartNumber})
        });

        const result = await response.json();

        if (result.success) {
            state.secondPart = {
                part_number: result.part_number,
                part_type: result.part_type,
                polarization: result.polarization,
                existing_connections: result.existing_connections || []
            };

            showConfirmation();
        } else {
            showStatus('connection-select-status', 'error', result.error);
        }
    } catch (error) {
        showStatus('connection-select-status', 'error', `Error: ${error.message}`);
    }
}

function cancelDisconnection() {
    state.selectedConnection = null;
    state.firstPart = null;
    state.connections = [];
    resetScanner();
}

// Show confirmation
function showConfirmation() {
    const detailsDiv = document.getElementById('confirm-details');

    if (state.action === 'connect') {
        detailsDiv.innerHTML = `
            <h3>Confirm Connection:</h3>
            <div style="margin: 15px 0;">
                <h4>First Part (Source):</h4>
                <p><strong>Part:</strong> ${state.firstPart.part_number}</p>
                <p><strong>Type:</strong> ${state.firstPart.part_type}</p>
                <p><strong>Polarization:</strong> ${state.firstPart.polarization}</p>
            </div>
            <div style="text-align: center; font-size: 24px; margin: 10px 0;">↓</div>
            <div style="margin: 15px 0;">
                <h4>Second Part (Target):</h4>
                <p><strong>Part:</strong> ${state.secondPart.part_number}</p>
                <p><strong>Type:</strong> ${state.secondPart.part_type}</p>
                <p><strong>Polarization:</strong> ${state.secondPart.polarization}</p>
            </div>
        `;
    } else {
        const conn = state.selectedConnection;
        let jumperNote = '';
        if (conn && conn.connected_to.startsWith('SNAP')) {
            jumperNote = `
                <div class="status-info status-message" style="text-align: left;">
                    <strong>${conn.part_number}</strong> → ${disconnectJumperText(conn)} → <strong>${conn.connected_to}</strong><br>
                    ${disconnectSnapText(conn.connected_to)}<br>
                    <small>The jumper cable stays in the SNAP. This records the backboard as unplugged from it; the long coax connection is not touched.</small>
                </div>`;
        } else if (conn && conn.connected_to_type === 'BACBOARD') {
            jumperNote = `
                <div class="status-info status-message" style="text-align: left;">
                    <small>Only the long coax → backboard connection is removed; the backboard's jumper / SNAP connection is not touched.</small>
                </div>`;
        }
        detailsDiv.innerHTML = `
            <h3>Confirm Disconnection:</h3>
            <div style="margin: 15px 0;">
                <h4>First Part:</h4>
                <p><strong>Part:</strong> ${state.firstPart.part_number}</p>
                <p><strong>Type:</strong> ${state.firstPart.part_type}</p>
            </div>
            <div style="text-align: center; font-size: 24px; margin: 10px 0;">✗</div>
            <div style="margin: 15px 0;">
                <h4>Second Part:</h4>
                <p><strong>Part:</strong> ${state.secondPart.part_number}</p>
                <p><strong>Type:</strong> ${state.secondPart.part_type}</p>
            </div>
            ${jumperNote}
        `;
    }

    goToStep('confirm');
}

function cancelOperation() {
    state.secondPart = null;
    resetScanner();
}

// Confirm and execute operation
async function confirmOperation() {
    const resultDiv = document.getElementById('result-message');
    resultDiv.innerHTML = '<div class="status-info status-message">⏳ Processing...</div>';

    // Set the continue button text
    const continueText = state.action === 'connect' ? 'Connecting' : 'Disconnecting';
    document.getElementById('continue-action-text').textContent = continueText;

    goToStep('result');

    try {
        const endpoint = state.action === 'connect' ? '/scanner/api/record-connection' : '/scanner/api/record-disconnection';

        // A disconnection is recorded the same way round as the
        // connection it undoes (source -> target), whichever end was scanned.
        const picked = state.action === 'disconnect' ? state.selectedConnection : null;
        const payload = picked ? {
            part_number: picked.part_number,
            part_type: picked.part_type,
            polarization: picked.polarization,
            connected_to: picked.connected_to,
            connected_to_type: picked.connected_to_type,
            connected_polarization: picked.connected_polarization
        } : {
            part_number: state.firstPart.part_number,
            part_type: state.firstPart.part_type,
            polarization: state.firstPart.polarization,
            connected_to: state.secondPart.part_number,
            connected_to_type: state.secondPart.part_type,
            connected_polarization: state.secondPart.polarization
        };
        state.selectedConnection = null;

        const response = await fetch(endpoint, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });

        const result = await response.json();

        if (result.success) {
            resultDiv.innerHTML = `<div class="status-success status-message">${result.message}</div>`;
        } else {
            resultDiv.innerHTML = `<div class="status-error status-message">${result.error}</div>`;
        }
    } catch (error) {
        resultDiv.innerHTML = `<div class="status-error status-message">Error: ${error.message}</div>`;
    }
}

// Show whose name scans will be recorded under
fetch('/scanner/api/whoami').then(r => r.json()).then(d => {
    const el = document.getElementById('signed-in-as');
    if (!el) return;
    el.textContent = d.user
        ? `Signed in as ${d.user}. Your scans and notes are recorded under this name.`
        : 'Not signed in: scans will be recorded without a name.';
}).catch(() => {});

// ===== CONNECT BACKBOARD FUNCTIONS =====
// The backboard's grid position and polarization decide its long
// coax, its jumper cable and its SNAP input, so the server works those
// out; this only collects the backboard and the position.

let backboardState = { part: null, direction: null, column: null, pol: null, plan: null };

function backboardEscape(text) {
    const div = document.createElement('div');
    div.textContent = text == null ? '' : String(text);
    return div.innerHTML;
}

function backboardStart(partInfo) {
    backboardState = { part: null, direction: null, column: null, pol: null, plan: null };
    document.querySelectorAll('#step-backboard-position .button-selected').forEach(b => b.classList.remove('button-selected'));
    document.getElementById('backboard-row-input').value = '';
    document.getElementById('backboard-row-group').classList.add('hidden');
    document.getElementById('backboard-part-status').innerHTML = '';
    document.getElementById('backboard-number-input').value = '';
    const scanInput = document.getElementById('backboard-scan-input');
    scanInput.value = '';
    scanInput.onkeypress = e => {
        if (e.key === 'Enter' && scanInput.value.trim()) backboardCheckPart(scanInput.value.trim());
    };
    if (partInfo) {
        backboardAccept(partInfo);
        return;
    }
    goToStep('backboard-part');
    scanInput.focus();
}

function backboardBuild(pol) {
    const number = document.getElementById('backboard-number-input').value;
    const statusDiv = document.getElementById('backboard-part-status');
    const prefix = partPrefixes[Object.keys(connectionChain).find(type => connectionChain[type] === terminalType)];
    if (!number || !prefix) {
        statusDiv.innerHTML = '<div class="status-error status-message">Enter the backboard number first</div>';
        return;
    }
    backboardCheckPart(`${prefix}${String(number).padStart(5, '0')}P${pol}`);
}

async function backboardCheckPart(partNumber) {
    const statusDiv = document.getElementById('backboard-part-status');
    statusDiv.innerHTML = '<div class="status-info status-message">⏳ Checking backboard...</div>';
    try {
        const response = await fetch('/scanner/api/validate-part', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({part_number: partNumber.toUpperCase()})
        });
        const result = await response.json();
        if (!result.success) {
            statusDiv.innerHTML = `<div class="status-error status-message">${backboardEscape(result.error)}</div>`;
            return;
        }
        if (connectionChain[result.part_type] !== terminalType) {
            statusDiv.innerHTML = `<div class="status-error status-message">${backboardEscape(result.part_number)} is a ${backboardEscape(result.part_type)}, not a backboard</div>`;
            return;
        }
        statusDiv.innerHTML = '';
        backboardAccept(result);
    } catch (error) {
        statusDiv.innerHTML = `<div class="status-error status-message">Error: ${backboardEscape(error.message)}</div>`;
    }
}

function backboardAccept(partInfo) {
    backboardState.part = { part_number: partInfo.part_number, polarization: String(partInfo.polarization) };
    const letter = backboardState.part.polarization === '2' ? 'B' : 'A';
    document.getElementById('backboard-part-display').innerHTML = `
        <h3>Backboard: ${backboardEscape(partInfo.part_number)}</h3>
        <p>Polarization P${backboardEscape(backboardState.part.polarization)}, so it must go to ${letter === 'A' ? 'an' : 'a'} <strong>${letter}</strong> input.</p>`;
    document.getElementById('backboard-position-status').innerHTML = '';
    goToStep('backboard-position');
    backboardUpdatePreview();
}

function backboardPick(field, value) {
    backboardState[field] = value;
    const prefix = { direction: 'bb-dir-', column: 'bb-col-', pol: 'bb-pol-' }[field];
    document.querySelectorAll(`[id^="${prefix}"]`).forEach(b => b.classList.remove('button-selected'));
    document.getElementById(prefix + value).classList.add('button-selected');
    if (field === 'direction') {
        const rowGroup = document.getElementById('backboard-row-group');
        if (value === 'C') {
            rowGroup.classList.add('hidden');
        } else {
            rowGroup.classList.remove('hidden');
            document.getElementById('backboard-row-input').focus();
        }
    }
    backboardUpdatePreview();
}

// Returns {gridCode, label} once every choice is made, else null
function backboardPosition() {
    const { direction, column, pol } = backboardState;
    if (!direction || !column || !pol) return null;
    let row = 0;
    if (direction !== 'C') {
        row = parseInt(document.getElementById('backboard-row-input').value, 10);
        if (!row || row < 1 || row > 21) return null;
    }
    const arrays = (gridConfig && gridConfig.arrays) || {};
    const arrayId = (arrays.core && arrays.core.array_id) || 'C';
    return {
        gridCode: `${arrayId}${direction}${String(row).padStart(3, '0')}E${String(column).padStart(2, '0')}`,
        label: `${direction}${row},${column}${pol}`
    };
}

function backboardUpdatePreview() {
    const position = backboardPosition();
    const statusDiv = document.getElementById('backboard-position-status');
    const nextBtn = document.getElementById('backboard-next-btn');
    document.getElementById('backboard-label-preview').textContent = position ? position.label : '---';
    statusDiv.innerHTML = '';
    let ok = !!position;
    // A P1 backboard must never go to a B input, nor a P2 backboard to an A input
    if (backboardState.pol && backboardState.part) {
        const needed = backboardState.part.polarization === '2' ? 'B' : 'A';
        if (backboardState.pol !== needed) {
            statusDiv.innerHTML = `<div class="status-error status-message">Polarization mismatch: ${backboardEscape(backboardState.part.part_number)} is P${backboardEscape(backboardState.part.polarization)} and can only go to ${needed === 'A' ? 'an' : 'a'} ${needed} input.</div>`;
            ok = false;
        }
    }
    nextBtn.disabled = !ok;
    nextBtn.classList.toggle('button-ready', ok);
}

function backboardLinkList(links) {
    return links.map(l => `<li>${backboardEscape(l.part_number)} → ${backboardEscape(l.connected_to)}</li>`).join('');
}

async function backboardPlan() {
    const position = backboardPosition();
    const statusDiv = document.getElementById('backboard-position-status');
    if (!position) return;
    statusDiv.innerHTML = '<div class="status-info status-message">⏳ Working out the connection...</div>';
    try {
        const response = await fetch('/scanner/api/backboard-plan', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ part_number: backboardState.part.part_number, grid_code: position.gridCode, pol: backboardState.pol })
        });
        const plan = await response.json();
        if (!plan.success) {
            statusDiv.innerHTML = `<div class="status-error status-message">${backboardEscape(plan.error)}</div>`;
            return;
        }
        statusDiv.innerHTML = '';
        backboardState.plan = plan;
        backboardShowPlan(plan);
    } catch (error) {
        statusDiv.innerHTML = `<div class="status-error status-message">Error: ${backboardEscape(error.message)}</div>`;
    }
}

function backboardShowPlan(plan) {
    const jumper = plan.jumper || {};
    let html = `
        <div class="part-display">
            <h3>${backboardEscape(plan.backboard)} at ${backboardEscape(plan.grid_code)}</h3>
            <p><strong>Jumper cable:</strong> ${backboardEscape(jumper.backboard_end)} → ${backboardEscape(jumper.snap_end)} (${backboardEscape(jumper.length_in)} in)</p>
            <p><strong>SNAP input:</strong> chassis ${backboardEscape(plan.chassis)}, slot ${backboardEscape(plan.slot)}, ADC ${backboardEscape(plan.port)} (${backboardEscape(plan.snap_part)})</p>
            <p><strong>Long coax:</strong> ${backboardEscape(plan.long_coax)}${plan.long_coax_known ? '' : ' (not in the parts list, so it will not be connected)'}</p>
        </div>`;
    if (plan.nothing_to_do) {
        html += '<div class="status-success status-message">This backboard is already connected here. Nothing to record.</div>';
    } else {
        if (plan.connects.length) {
            html += `<div class="status-info status-message" style="text-align: left;"><strong>Will connect:</strong><ul style="margin: 8px 20px;">${backboardLinkList(plan.connects)}</ul></div>`;
        }
        if (plan.disconnects.length) {
            html += `<div class="status-info status-message" style="text-align: left; background-color: #fff3cd; border-color: #ffc107; color: #333;"><strong>These are in the way and will be disconnected first:</strong><ul style="margin: 8px 20px;">${backboardLinkList(plan.disconnects)}</ul></div>`;
        }
    }
    document.getElementById('backboard-plan-display').innerHTML = html;
    const button = document.getElementById('backboard-confirm-btn');
    button.disabled = plan.nothing_to_do;
    button.textContent = plan.disconnects.length ? 'Replace and Connect' : 'Confirm';
    goToStep('backboard-confirm');
}

async function backboardConfirm() {
    const button = document.getElementById('backboard-confirm-btn');
    const plan = backboardState.plan;
    const position = backboardPosition();
    if (!plan || !position) return;
    button.disabled = true;
    const resultDiv = document.getElementById('backboard-result');
    try {
        const response = await fetch('/scanner/api/connect-backboard', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                part_number: plan.backboard,
                grid_code: plan.grid_code,
                pol: backboardState.pol,
                // only agree to replacing what the person was actually shown
                replace: plan.disconnects.length > 0
            })
        });
        const result = await response.json();
        if (result.success) {
            resultDiv.innerHTML = `<div class="status-success status-message">${backboardEscape(result.message)}</div>`;
        } else if (result.needs_replace) {
            // something changed since the preview: show the new plan instead of recording
            backboardState.plan = result;
            backboardShowPlan(result);
            return;
        } else {
            resultDiv.innerHTML = `<div class="status-error status-message">${backboardEscape(result.error)}</div>`;
        }
    } catch (error) {
        resultDiv.innerHTML = `<div class="status-error status-message">Error: ${backboardEscape(error.message)}</div>`;
    }
    goToStep('backboard-result');
}

function backboardAnother() {
    backboardStart();
}

// ===== POSITION ASSIGNMENT FUNCTIONS =====

// Grid configuration (loaded from server)
let gridConfig = null;
let currentArray = null;

// Position assignment state
let positionState = {
    antenna: null,
    array: null,
    direction: null,
    offset: null,
    eastCol: null,
    gridCode: null
};

// Load grid configuration
async function loadGridConfig() {
    if (gridConfig) return gridConfig;

    try {
        const response = await fetch('/scanner/api/grid-config');
        const result = await response.json();
        if (result.success) {
            gridConfig = result;
            populateArraySelector();
            return gridConfig;
        }
    } catch (error) {
        console.error('Error loading grid config:', error);
    }
    return null;
}

// Populate array selector dropdown
function populateArraySelector() {
    const select = document.getElementById('position-array-select');
    if (!gridConfig || !gridConfig.arrays) return;

    select.innerHTML = '';

    // Add arrays from config
    for (const [arrayName, arrayData] of Object.entries(gridConfig.arrays)) {
        const option = document.createElement('option');
        option.value = arrayName;
        option.textContent = `${arrayName.charAt(0).toUpperCase() + arrayName.slice(1)} (${arrayData.array_id})`;
        select.appendChild(option);
    }

    // Select first array by default
    if (select.options.length > 0) {
        select.selectedIndex = 0;
        updateArraySelection();
    }
}

// Update UI when array selection changes
function updateArraySelection() {
    const select = document.getElementById('position-array-select');
    const arrayName = select.value;

    if (!gridConfig || !gridConfig.arrays || !arrayName) return;

    currentArray = gridConfig.arrays[arrayName];
    positionState.array = arrayName;

    // Update east column constraints
    const eastInput = document.getElementById('position-east-input');
    const eastRange = document.getElementById('east-col-range');
    eastInput.min = 1;
    eastInput.max = currentArray.east_columns;
    eastRange.textContent = `(1-${currentArray.east_columns})`;
    eastInput.placeholder = `e.g., 1-${currentArray.east_columns}`;

    // Update row offset constraints
    const offsetInput = document.getElementById('position-offset-input');
    const offsetRange = document.getElementById('row-offset-range');
    const maxRows = Math.max(currentArray.north_rows, currentArray.south_rows);
    offsetInput.min = 1;
    offsetInput.max = maxRows;
    offsetRange.textContent = `(1-${maxRows})`;
    offsetInput.placeholder = `e.g., 1-${maxRows}`;

    // Reset selections when array changes
    positionState.direction = null;
    positionState.offset = null;
    positionState.eastCol = null;
    positionState.gridCode = null;

    document.querySelectorAll('#step-assign-position-grid .button-selected').forEach(btn => {
        btn.classList.remove('button-selected');
    });
    offsetInput.value = '';
    eastInput.value = '';
    document.getElementById('position-offset-group').classList.add('hidden');
    document.getElementById('grid-code-preview').textContent = '---';
    document.getElementById('position-status-check').innerHTML = '';
    document.getElementById('assign-position-btn').disabled = true;
}

function selectPositionMethod(method) {
    positionState.method = method;
    mountPartEntry(`position-${method}`, method === 'barcode' ? {
        mode: 'barcode',
        label: 'Scan or Type Antenna Number:',
        onPart: validateAntennaAndProceed
    } : {
        mode: 'manual',
        fixedType: 'ANTENNA',          // an antenna as a whole: no polarization
        label: 'Antenna Number (1-99999):',
        submitLabel: 'Submit',
        onPart: validateAntennaAndProceed
    });
    goToStep(`assign-position-${method}`);
}

async function validateAntennaAndProceed(antennaNumber, entry) {
    entry.status('info', '⏳ Validating antenna...');

    try {
        // An antenna is in the parts table once per polarization; either will do
        const cleanAntenna = antennaNumber.replace(/P[12]$/i, '');
        let found = false;
        for (const pol of ['P1', 'P2']) {
            const result = await postJson('/scanner/api/validate-part', {part_number: cleanAntenna + pol});
            if (result.success && result.part_type === 'ANTENNA') {
                found = true;
                break;
            }
        }
        if (!found) {
            entry.status('error', '❌ Antenna not found in database');
            return;
        }
        positionState.antenna = cleanAntenna;

        const posResult = await postJson('/scanner/api/get-antenna-position', {antenna_number: cleanAntenna});
        if (posResult.success && posResult.position) {
            entry.status('info', `⚠️ Antenna already at position: ${posResult.position.grid_code}`);
            setTimeout(() => proceedToGridSelection(posResult.position.grid_code), 1500);
        } else {
            entry.status('success', '✓ Valid antenna');
            setTimeout(() => proceedToGridSelection(), 800);
        }
    } catch (error) {
        entry.status('error', `Error: ${error.message}`);
    }
}

async function proceedToGridSelection(existingGridCode = null) {
    await loadGridConfig();

    const displayDiv = document.getElementById('position-antenna-display');
    displayDiv.innerHTML = `
        <h3>Antenna: ${positionState.antenna}</h3>
        ${existingGridCode ? `<p style="color: #ff6600;">Current position: ${existingGridCode}</p>` : ''}
    `;

    // Reset position state
    positionState.direction = null;
    positionState.offset = null;
    positionState.eastCol = null;
    positionState.gridCode = null;

    // Clear selections
    document.querySelectorAll('#step-assign-position-grid .button-selected').forEach(btn => {
        btn.classList.remove('button-selected');
    });
    document.getElementById('position-offset-input').value = '';
    document.getElementById('position-east-input').value = '';
    document.getElementById('position-offset-group').classList.add('hidden');
    document.getElementById('grid-code-preview').textContent = '---';
    document.getElementById('position-status-check').innerHTML = '';
    document.getElementById('assign-position-btn').disabled = true;

    goToStep('assign-position-grid');
}

function selectDirection(direction) {
    positionState.direction = direction;

    // Update button selection
    ['C', 'N', 'S'].forEach(dir => {
        const btn = document.getElementById('dir-' + dir);
        if (dir === direction) {
            btn.classList.add('button-selected');
        } else {
            btn.classList.remove('button-selected');
        }
    });

    // Show/hide offset input
    const offsetGroup = document.getElementById('position-offset-group');
    const offsetInput = document.getElementById('position-offset-input');

    if (direction === 'C') {
        offsetGroup.classList.add('hidden');
        offsetInput.value = '';
        positionState.offset = 0;
    } else {
        offsetGroup.classList.remove('hidden');
        offsetInput.value = '';
        positionState.offset = null;
    }

    updateGridCodePreview();
}

// Setup event listeners for offset and east column
document.addEventListener('DOMContentLoaded', function() {
    const offsetInput = document.getElementById('position-offset-input');
    const eastInput = document.getElementById('position-east-input');

    if (offsetInput) {
        offsetInput.addEventListener('input', function() {
            const value = parseInt(this.value);
            if (!currentArray) {
                positionState.offset = null;
                updateGridCodePreview();
                return;
            }

            const maxRows = Math.max(currentArray.north_rows, currentArray.south_rows);
            if (value >= 1 && value <= maxRows) {
                positionState.offset = value;
            } else {
                positionState.offset = null;
            }
            updateGridCodePreview();
        });
    }

    if (eastInput) {
        eastInput.addEventListener('input', function() {
            const value = parseInt(this.value);
            if (!currentArray) {
                positionState.eastCol = null;
                updateGridCodePreview();
                return;
            }

            if (value >= 1 && value <= currentArray.east_columns) {
                positionState.eastCol = value;
            } else {
                positionState.eastCol = null;
            }
            updateGridCodePreview();
        });
    }
});

async function updateGridCodePreview() {
    const previewSpan = document.getElementById('grid-code-preview');
    const statusDiv = document.getElementById('position-status-check');
    const assignBtn = document.getElementById('assign-position-btn');

    // Check if all required fields are filled
    if (!positionState.direction || positionState.eastCol === null) {
        previewSpan.textContent = '---';
        statusDiv.innerHTML = '';
        assignBtn.disabled = true;
        return;
    }

    // Check offset for N/S
    if (positionState.direction !== 'C' && !positionState.offset) {
        previewSpan.textContent = '---';
        statusDiv.innerHTML = '';
        assignBtn.disabled = true;
        return;
    }

    // Build grid code
    if (!currentArray) {
        previewSpan.textContent = '---';
        statusDiv.innerHTML = '';
        assignBtn.disabled = true;
        return;
    }

    const arrayId = currentArray.array_id;
    const direction = positionState.direction;
    const offset = positionState.direction === 'C' ? '000' : String(positionState.offset).padStart(3, '0');
    const eastCol = String(positionState.eastCol).padStart(2, '0');

    const gridCode = `${arrayId}${direction}${offset}E${eastCol}`;
    positionState.gridCode = gridCode;
    previewSpan.textContent = gridCode;

    // Check if position is occupied
    statusDiv.innerHTML = '<div class="status-info status-message">⏳ Checking position...</div>';

    try {
        const response = await fetch('/scanner/api/check-position', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({grid_code: gridCode})
        });

        const result = await response.json();

        if (result.success) {
            if (result.occupied) {
                statusDiv.innerHTML = `<div class="status-error status-message">⚠️ Position occupied by ${result.antenna}</div>`;
                assignBtn.disabled = false; // Allow overwrite
                assignBtn.textContent = 'Overwrite Position';
            } else {
                statusDiv.innerHTML = '<div class="status-success status-message">✓ Position available</div>';
                assignBtn.disabled = false;
                assignBtn.textContent = 'Assign Position';
            }
        } else {
            statusDiv.innerHTML = `<div class="status-error status-message">❌ ${result.error}</div>`;
            assignBtn.disabled = true;
        }
    } catch (error) {
        statusDiv.innerHTML = `<div class="status-error status-message">Error: ${error.message}</div>`;
        assignBtn.disabled = true;
    }
}

async function submitPositionAssignment() {
    const resultDiv = document.getElementById('position-assignment-result');
    resultDiv.innerHTML = '<div class="status-info status-message">⏳ Assigning position...</div>';

    goToStep('assign-position-result');

    try {
        const response = await fetch('/scanner/api/assign-position', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                antenna_number: positionState.antenna,
                grid_code: positionState.gridCode,
                allow_overwrite: true
            })
        });

        const result = await response.json();

        if (result.success) {
            resultDiv.innerHTML = `
                <div class="status-success status-message">
                    <h3>✓ Position Assigned Successfully</h3>
                    <p><strong>Antenna:</strong> ${positionState.antenna}</p>
                    <p><strong>Grid Position:</strong> ${positionState.gridCode}</p>
                    <p style="margin-top: 15px;">
                        <a href="/visualize/grid?antenna=${positionState.antenna}" style="color: inherit; text-decoration: underline;">
                            View in Visualizer →
                        </a>
                    </p>
                </div>
            `;
        } else {
            resultDiv.innerHTML = `<div class="status-error status-message">❌ ${result.error}</div>`;
        }
    } catch (error) {
        resultDiv.innerHTML = `<div class="status-error status-message">Error: ${error.message}</div>`;
    }
}

function goBackFromGrid() {
    goToStep(positionState.method ? `assign-position-${positionState.method}` : 'assign-position-method');
}

// ============================================================
// INSERT PART NOTES FUNCTIONS
// ============================================================
function selectNoteMethod(method) {
    mountPartEntry(`note-${method}`, {
        mode: method,
        types: entryTypes,
        submitLabel: 'Continue',
        onPart: validateNotePartNumber
    });
    goToStep(`add-note-${method}`);
}

async function validateNotePartNumber(partNumber, entry) {
    try {
        const result = await postJson('/scanner/api/validate-part', {part_number: partNumber});

        if (result.success) {
            state.notePart = {
                part_number: partNumber,
                part_type: result.part_type,
                polarization: result.polarization
            };
            showNoteEntryScreen();
        } else {
            entry.status('error', `❌ Part ${partNumber} not found in database`);
        }
    } catch (error) {
        entry.status('error', `Error: ${error.message}`);
    }
}

function showNoteEntryScreen() {

    const part = state.notePart;
    const displayDiv = document.getElementById('note-part-display');

    if (!part) {
        console.error('No part in state!');
        return;
    }

    displayDiv.innerHTML = `
        <h3>Part to Add Note To</h3>
        <p><strong>Part Number:</strong> ${part.part_number}</p>
        <p><strong>Type:</strong> ${part.part_type}</p>
        ${part.polarization ? `<p><strong>Polarization:</strong> ${part.polarization}</p>` : ''}
    `;

    document.getElementById('note-text-input').value = '';
    document.getElementById('note-text-status').innerHTML = '';
    goToStep('add-note-text');

    setTimeout(() => document.getElementById('note-text-input').focus(), 100);
}

async function submitNote() {
    const noteText = document.getElementById('note-text-input').value.trim();

    if (!noteText) {
        showStatus('note-text-status', 'error', 'Please enter a note');
        return;
    }

    if (!state.notePart) {
        showStatus('note-text-status', 'error', 'No part selected');
        return;
    }
    document.getElementById('note-text-status').innerHTML = '';

    // Show button feedback - change to green
    const submitBtn = document.getElementById('submit-note-btn');
    const originalBg = submitBtn.style.backgroundColor;
    const originalBorder = submitBtn.style.borderColor;
    submitBtn.style.backgroundColor = '#28a745';
    submitBtn.style.borderColor = '#28a745';
    submitBtn.style.color = '#fff';

    try {
        const response = await fetch('/scanner/api/add-note', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                part_number: state.notePart.part_number,
                note: noteText
            })
        });

        const result = await response.json();
        const resultDiv = document.getElementById('note-result-message');

        if (result.success) {
            resultDiv.innerHTML = `
                <div class="status-success status-message">
                    <h3>✓ Note Added Successfully</h3>
                    <p><strong>Part:</strong> ${state.notePart.part_number}</p>
                    <p><strong>Note:</strong> ${noteText}</p>
                </div>
            `;
        } else {
            resultDiv.innerHTML = `<div class="status-error status-message">❌ ${result.error}</div>`;
        }

        goToStep('add-note-result');
    } catch (error) {
        showStatus('note-text-status', 'error', 'Error adding note: ' + error.message);
    } finally {
        // Restore button color after a delay to show feedback
        setTimeout(() => {
            submitBtn.style.backgroundColor = originalBg;
            submitBtn.style.borderColor = originalBorder;
            submitBtn.style.color = '';
        }, 300);
    }
}

function cancelAddNote() {
    resetScanner();
}

