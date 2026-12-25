# Build needs the internet. Running does not:
#   docker build -t forge .
#   docker run --rm --network none --cpus 2 --memory 4g -v "$PWD/examples/bracket:/task:ro" -v "$PWD/out:/out" forge run /task -o /out
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libglu1-mesa libgl1 libxrender1 libxcursor1 libxft2 libxinerama1 libgomp1 tesseract-ocr util-linux && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 MPLCONFIGDIR=/tmp/mpl PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "-m", "forge"]
