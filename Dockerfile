FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 OMP_THREAD_LIMIT=2
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-writer libreoffice-impress libreoffice-calc fonts-noto-cjk tesseract-ocr-eng tesseract-ocr-jpn tesseract-ocr && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir fastapi==0.121.3 uvicorn==0.38.0 python-multipart==0.0.22 pymupdf==1.26.7 pillow==12.2.0 numpy==2.3.5 onnxruntime==1.23.2 firecrawl-anydoc==0.2.5 httpx==0.28.1
RUN python -c "from urllib.request import urlretrieve; urlretrieve('https://huggingface.co/docling-project/docling-layout-heron-onnx/resolve/40bde044036bb181c130ddf6c51792187268748f/model.onnx','/heron.onnx')"
RUN echo "59c81a3a2923042d85034ffc487f8f47e4854117e879aef89b2b9f728fb4922a  /heron.onnx" | sha256sum -c -
RUN useradd -m parser && mkdir /data && chown parser /data
USER parser
WORKDIR /app
COPY *.py *.html ./
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","8000"]
