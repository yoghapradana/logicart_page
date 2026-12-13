"""All editable site content lives here. Edit this file, not the templates."""

SITE = {
    "name": "Logic Art",
    "tagline": "From idea to working product.",
    "description": "We design and build embedded systems, web apps and data tools.",
    "email": "hello@example.com",
    "phone": "+62 000-0000-0000",
    "whatsapp": "620000000000",  # digits only, with country code
    "location": "Your City, Country",
    "socials": [
        {"label": "GitHub", "url": "#"},
        {"label": "LinkedIn", "url": "#"},
        {"label": "Instagram", "url": "#"},
    ],
}

STATS = [
    {"value": 40, "suffix": "+", "label": "Projects delivered"},
    {"value": 12, "suffix": "", "label": "Happy clients"},
    {"value": 5, "suffix": "", "label": "Team members"},
    {"value": 98, "suffix": "%", "label": "Satisfaction"},
]

ABOUT = {
    "eyebrow": "About us",
    "title": "Hardware and software, built together.",
    "text": (
        "We are a small team that covers the whole stack: schematics and "
        "firmware on one side, web apps and dashboards on the other. "
        "Replace this paragraph with your own story, mission and what makes "
        "your team different."
    ),
    "points": [
        {"title": "Fast prototyping", "text": "Working demos in days, not months."},
        {"title": "Clean handover", "text": "Documented code and diagrams."},
    ],
}

SERVICES = [
    {
        "icon": "chip",
        "title": "Embedded & IoT",
        "text": "Firmware, sensors, telemetry and cloud dashboards on ESP32, STM32 and more.",
    },
    {
        "icon": "code",
        "title": "Web & Apps",
        "text": "Flask and full-stack web applications, admin panels and internal tools.",
    },
    {
        "icon": "board",
        "title": "PCB & Hardware",
        "text": "Schematic capture, PCB layout, assembly and enclosure design.",
    },
    {
        "icon": "brain",
        "title": "Data & ML",
        "text": "Data pipelines, model training and deployment for small-scale products.",
    },
]

TEAM = [
    {
        "slug": "member-one",
        "name": "Member One",
        "role": "Team Lead / Embedded Engineer",
        "bio": "Short bio. Firmware, hardware bring-up and system architecture.",
        "skills": ["C/C++", "ESP32", "STM32", "PCB"],
        "links": [{"label": "GitHub", "url": "#"}, {"label": "LinkedIn", "url": "#"}],
    },
    {
        "slug": "member-two",
        "name": "Member Two",
        "role": "Full-stack Developer",
        "bio": "Short bio. Flask, databases and clean user interfaces.",
        "skills": ["Python", "Flask", "SQL", "JavaScript"],
        "links": [{"label": "GitHub", "url": "#"}],
    },
    {
        "slug": "member-three",
        "name": "Member Three",
        "role": "Hardware Designer",
        "bio": "Short bio. Schematics, PCB layout and 3D-printed enclosures.",
        "skills": ["KiCad", "OpenSCAD", "3D Printing"],
        "links": [{"label": "LinkedIn", "url": "#"}],
    },
    {
        "slug": "member-four",
        "name": "Member Four",
        "role": "ML / Data Engineer",
        "bio": "Short bio. Data pipelines, model experiments and evaluation.",
        "skills": ["Python", "PyTorch", "Pandas"],
        "links": [{"label": "GitHub", "url": "#"}],
    },
]

# categories are used for the portfolio filter buttons
PROJECTS = [
    {
        "slug": "sensor-logger",
        "title": "Sensor Data Logger",
        "category": "IoT",
        "status": "Completed",
        "progress": 100,
        "year": 2026,
        "lead": "member-one",
        "summary": "ESP32 logger with NTP time, database storage and a live web status page.",
        "description": (
            "A battery-friendly data logger that samples analog sensors, "
            "timestamps them over NTP and pushes readings to a database. "
            "A small web page shows the current status and supports OTA updates."
        ),
        "highlights": [
            "Reliable timestamps via NTP",
            "Database logging with retry queue",
            "Over-the-air firmware updates",
        ],
        "tech": ["ESP32", "PlatformIO", "MariaDB", "C++"],
    },
    {
        "slug": "school-portal",
        "title": "School Portal",
        "category": "Web",
        "status": "Completed",
        "progress": 100,
        "year": 2026,
        "lead": "member-two",
        "summary": "Web portal for attendance, announcements and assessments.",
        "description": (
            "A role-based web application for teachers and administrators with "
            "attendance tracking, announcements and exportable reports."
        ),
        "highlights": ["Role-based access", "CSV / PDF export", "Mobile friendly"],
        "tech": ["Flask", "SQLite", "Jinja2", "JavaScript"],
    },
    {
        "slug": "smoke-detector-kit",
        "title": "Smoke Detection Trainer Kit",
        "category": "IoT",
        "status": "In progress",
        "progress": 60,
        "year": 2026,
        "lead": "member-one",
        "summary": "Teaching kit for gas and smoke sensing with alarm output and MQTT telemetry.",
        "description": (
            "A trainer kit that lets students explore analog sensing, "
            "thresholds and alarm logic, with data forwarded to a dashboard."
        ),
        "highlights": ["Analog + digital sensing", "Buzzer / LED alarm", "MQTT telemetry"],
        "tech": ["ESP8266", "MQ-2", "MQTT"],
    },
    {
        "slug": "led-matrix-enclosure",
        "title": "LED Matrix Enclosure",
        "category": "Hardware",
        "status": "Completed",
        "progress": 100,
        "year": 2026,
        "lead": "member-three",
        "summary": "Parametric enclosure for a display built from chained 8x8 LED modules.",
        "description": (
            "A fully parametric OpenSCAD enclosure that adapts to the number "
            "of chained modules and prints without supports."
        ),
        "highlights": ["Parametric design", "Support-free printing", "Snap-fit lid"],
        "tech": ["OpenSCAD", "PLA / PETG"],
    },
    {
        "slug": "activation-experiments",
        "title": "Activation Function Experiments",
        "category": "ML",
        "status": "Completed",
        "progress": 100,
        "year": 2026,
        "lead": "member-four",
        "summary": "Comparing sine-based activation variants on MNIST and CIFAR-10.",
        "description": (
            "A small research pipeline that trains the same networks with "
            "different activation functions and reports accuracy and stability."
        ),
        "highlights": ["Reproducible runs", "Side-by-side comparison", "Plots and tables"],
        "tech": ["Python", "PyTorch", "Matplotlib"],
    },
    {
        "slug": "usb-hid-display",
        "title": "USB HID Info Display",
        "category": "Hardware",
        "status": "Completed",
        "progress": 100,
        "year": 2026,
        "lead": "member-one",
        "summary": "Blue Pill display that shows PC time, date and now-playing media.",
        "description": (
            "A USB HID device with a small character LCD. A companion desktop "
            "app sends the current time and media information."
        ),
        "highlights": ["No drivers needed", "I2C LCD", "Desktop companion app"],
        "tech": ["STM32", "USB HID", "I2C", "Python"],
    },
]

PROCESS = [
    {"title": "Discovery", "text": "We talk through your goal, constraints and budget."},
    {"title": "Design", "text": "Architecture, wiring or wireframes, and a clear scope."},
    {"title": "Build", "text": "Iterative development with demos along the way."},
    {"title": "Test & handover", "text": "Testing, documentation and support after delivery."},
]

TECH = [
    "Python", "Flask", "C/C++", "ESP32", "STM32", "PlatformIO", "MQTT",
    "SQL", "PyTorch", "OpenSCAD", "KiCad", "JavaScript",
]

TESTIMONIALS = [
    {
        "quote": "Replace with a real client quote. Keep it short and specific.",
        "name": "Client Name",
        "role": "Company / Role",
    },
    {
        "quote": "Another quote about communication, quality or delivery time.",
        "name": "Client Name",
        "role": "Company / Role",
    },
    {
        "quote": "A third quote. Delete this block if you have no testimonials yet.",
        "name": "Client Name",
        "role": "Company / Role",
    },
]