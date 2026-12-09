
(function () {
    const translations = {
        en: {
            "hello": "Hello,",
            "welcome": "Welcome to your SmartGov learning dashboard.",
            "learn_today": "Let's learn something new today!",
            "class": "Class",
            "roll_number": "Roll Number",
            "total_stars": "Total Stars",
            "daily_streak": "Daily Streak",
            "what_to_learn": "What would you like to learn today?",
            "library": "Library",
            "books_notes": "Books and notes",
            "ask_doubt": "Ask a Doubt",
            "questions_answered": "Get your questions answered",
            "snap_learn": "Snap & Learn",
            "pictures": "Learn from pictures",
            "quiz": "Quiz",
            "test_knowledge": "Test your knowledge",
            "flashcards": "Flashcards",
            "revise_topics": "Revise important topics",
            "my_progress": "My Progress",
            "track_learning": "Track your learning",
            "leaderboard": "Leaderboard",
            "compare_achievements": "Compare your achievements"
        },
        kn: {
            "hello": "ನಮಸ್ಕಾರ,",
            "welcome": "ನಿಮ್ಮ SmartGov ಕಲಿಕಾ ಡ್ಯಾಶ್‌ಬೋರ್ಡ್‌ಗೆ ಸ್ವಾಗತ.",
            "learn_today": "ಇಂದು ಹೊಸದನ್ನು ಕಲಿಯೋಣ!",
            "class": "ತರಗತಿ",
            "roll_number": "ಕ್ರಮ ಸಂಖ್ಯೆ",
            "total_stars": "ಒಟ್ಟು ನಕ್ಷತ್ರಗಳು",
            "daily_streak": "ದೈನಂದಿನ ಕಲಿಕಾ ಸರಣಿ",
            "what_to_learn": "ಇಂದು ನೀವು ಏನು ಕಲಿಯಲು ಬಯಸುತ್ತೀರಿ?",
            "library": "ಗ್ರಂಥಾಲಯ",
            "books_notes": "ಪುಸ್ತಕಗಳು ಮತ್ತು ಟಿಪ್ಪಣಿಗಳು",
            "ask_doubt": "ಪ್ರಶ್ನೆ ಕೇಳಿ",
            "questions_answered": "ನಿಮ್ಮ ಪ್ರಶ್ನೆಗಳಿಗೆ ಉತ್ತರ ಪಡೆಯಿರಿ",
            "snap_learn": "ಚಿತ್ರದಿಂದ ಕಲಿಯಿರಿ",
            "pictures": "ಚಿತ್ರಗಳ ಮೂಲಕ ಕಲಿಯಿರಿ",
            "quiz": "ರಸಪ್ರಶ್ನೆ",
            "test_knowledge": "ನಿಮ್ಮ ಜ್ಞಾನವನ್ನು ಪರೀಕ್ಷಿಸಿ",
            "flashcards": "ಫ್ಲ್ಯಾಶ್ ಕಾರ್ಡ್‌ಗಳು",
            "revise_topics": "ಪ್ರಮುಖ ವಿಷಯಗಳನ್ನು ಪುನರಾವರ್ತಿಸಿ",
            "my_progress": "ನನ್ನ ಪ್ರಗತಿ",
            "track_learning": "ನಿಮ್ಮ ಕಲಿಕೆಯ ಪ್ರಗತಿಯನ್ನು ಗಮನಿಸಿ",
            "leaderboard": "ಮುಂಚೂಣಿ ಪಟ್ಟಿ",
            "compare_achievements": "ನಿಮ್ಮ ಸಾಧನೆಗಳನ್ನು ಹೋಲಿಸಿ"
        }
    };

    let currentLanguage = "en";

    function getSavedLanguage() {
        try {
            const saved = localStorage.getItem("smartgov_language");
            return saved === "kn" ? "kn" : "en";
        } catch (error) {
            return "en";
        }
    }

    function applyTranslations() {
        document.querySelectorAll("[data-i18n]").forEach(function (element) {
            const key = element.getAttribute("data-i18n");
            const translation = translations[currentLanguage][key];

            if (translation) {
                element.textContent = translation;
            }
        });

        document.documentElement.lang = currentLanguage;

        const button = document.getElementById("language-toggle");

        if (button) {
            button.textContent = currentLanguage === "en" ? "ಕನ್ನಡ" : "English";
            button.title = currentLanguage === "en"
                ? "Switch to Kannada"
                : "Switch to English";
            button.setAttribute("aria-label", button.title);
        }
    }

    function setLanguage(language) {
        currentLanguage = language === "kn" ? "kn" : "en";

        try {
            localStorage.setItem("smartgov_language", currentLanguage);
        } catch (error) {
            // Continue even if browser storage is unavailable.
        }

        applyTranslations();
    }

    function toggleLanguage() {
        setLanguage(currentLanguage === "en" ? "kn" : "en");
    }

    window.t = function (key) {
        return translations[currentLanguage][key] || key;
    };

    window.setLanguage = setLanguage;
    window.toggleLanguage = toggleLanguage;

    document.addEventListener("DOMContentLoaded", function () {
        currentLanguage = getSavedLanguage();
        applyTranslations();
    });
})();
function t(key) { return key; }