# StudyMate - Student Study Management App

A fullstack study management application built for 
students to manage everything academic in one place. 
I built this because I was tired of switching between 
different apps for notes, schedules, and deadlines.

## Features

- Notes management organized by subject
- Subject-wise AI assistant for doubt solving
- Quiz generation and practice
- Timetable planner
- Document storage and management
- PDF generator for notes and reports
- Semester-wise organization
- Performance statistics and analytics
- Deadline tracker
- Task management

## Project Structure

AMD/
├── database/         # Database schema and config
├── models/           # Database models
├── routes/           # API route handlers
├── static/           # CSS, JS, assets
├── templates/        # HTML templates
├── utils/            # Helper functions
├── app.py            # Main application entry
├── config.py         # App configuration
├── .env.example      # Environment variables template
└── requirements.txt

## Tech Stack

- Frontend: HTML, CSS, JavaScript
- Backend: Python, FastAPI
- Database: PostgreSQL
- AI Integration: OpenAI API (subject-wise assistant)
- PDF Generation: Python PDF library
- Storage: Document and file management

## How to Run Locally

1. Clone the repository:
   git clone https://github.com/shravaniii2606/AMD.git

2. Install dependencies:
   pip install -r requirements.txt

3. Set up environment variables:
   cp .env.example .env
  
4. Start the application:
   uvicorn app:app --reload

5. Open your browser at:
   http://localhost:8000

## What I learned

- Structuring a large fullstack project with 
  proper separation of concerns
- Building multiple features within one application
- OpenAI API integration for subject-specific responses
- PDF generation using Python
- Managing environment variables securely
- Route organization in FastAPI for scalable code
