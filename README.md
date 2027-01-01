# 🏏 MatchLens – AI-Powered Sports Match Video Summarization
## 🚀 Live Demo

👉 [Click here to explore MatchLens](https://matchlens-sportsanalyzer.streamlit.app/)


MatchLens is an AI-powered sports video analysis application designed to simplify the process of reviewing long sports matches. It analyzes uploaded match videos and generates meaningful summaries, helping users focus on important moments instead of watching the entire recording.

## 🚀 Features

- **Video Upload:** Upload sports match videos for analysis.
- **AI-Powered Summarization:** Generate concise summaries of match videos.
- **Cricket Highlights:** Identify important cricket moments, including sixes.
- **Automated Analysis:** Reduce the time required to manually review match footage.
- **Interactive Interface:** Simple and user-friendly interface built with Streamlit.

## 🛠️ Technologies Used

- **Python** – Core programming language.
- **Streamlit** – Interactive web application.
- **OpenCV** – Video processing and analysis.
- **AI/ML Techniques** – Sports event analysis and summarization.

## 📂 Project Structure

```text
MatchLens/
│
├── app.py
├── matchlens_core.py
├── requirements.txt
├── requirements-whisper.txt
├── README.md
├── run_windows.bat
└── MatchLens/
```

## ⚙️ Installation and Setup

### 1. Clone the Repository

```bash
git clone https://github.com/ananyacs22/MatchLens.git
```

### 2. Navigate to the Project Folder

```bash
cd MatchLens
```

### 3. Create a Virtual Environment

```bash
python -m venv venv
```

### 4. Activate the Virtual Environment

**Windows:**

```bash
venv\Scripts\activate
```

### 5. Install Dependencies

```bash
pip install -r requirements.txt
```

For additional Whisper dependencies, if required:

```bash
pip install -r requirements-whisper.txt
```

### 6. Run the Application

```bash
streamlit run app.py
```

Open the local URL displayed in the terminal to access MatchLens.

## 🎯 Objective

The main objective of MatchLens is to make sports video analysis faster and easier by using AI-based techniques to identify important match events and generate concise summaries.

## 🔮 Future Enhancements

- Support for more sports.
- Improved event detection accuracy.
- More detailed match statistics.
- Enhanced highlight generation.
- Better automated video summarization.

## 👩‍💻 Project

**MatchLens – AI-Powered Sports Match Video Summarization**

Developed as an academic project.

## New features

- Scoreboard reading (turn on the toggle, then set the box around the score; runs/wickets order, e.g. 186/4).
- Short and detailed written summaries.
- Editing of detected moments.
- Downloadable highlight reel.

## Login

Accounts are stored in data/users.db (not committed). Passwords are salted scrypt hashes; 5 wrong attempts lock an account for 15 minutes.
