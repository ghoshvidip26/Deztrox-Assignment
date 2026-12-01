from fastapi import FastAPI

app = FastAPI(
    title="Dextroz Finance Automation",
    description="Read-only financial reconciliation and receivables automation",
    version="1.0.0"
)

@app.get("/")
def root():
    return {
        "message": "Dextroz Finance Automation API",
        "status": "running"
    }

@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }