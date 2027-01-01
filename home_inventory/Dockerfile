FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Background remover (U-2-Net "silueta", Apache 2.0), checked against a known fingerprint.
RUN python -c "import hashlib,os,urllib.request as u; d=u.urlopen('https://github.com/danielgatis/rembg/releases/download/v0.0.0/silueta.onnx',timeout=300).read(); assert hashlib.sha256(d).hexdigest()=='75da6c8d2f8096ec743d071951be73b4a8bc7b3e51d9a6625d63644f90ffeedb'; os.makedirs('models'); open('models/silueta.onnx','wb').write(d)"
COPY *.py seed.json ./
COPY static ./static
CMD ["python", "-u", "server.py"]
