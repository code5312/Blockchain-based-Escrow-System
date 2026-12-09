# 빌드 컨텍스트는 저장소 루트: docker build -f backend/Dockerfile .
# 비밀값(개인키·토큰)은 이미지에 넣지 않는다. 실행 시 환경변수(플랫폼 시크릿)로만 주입한다.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY backend/app backend/app
# 공개 주소만 들어 있는 배포 결과(ROOT/deployments). 로컬·테스트 배포 파일은 .dockerignore 로 제외된다.
COPY deployments deployments

# config.py 의 ROOT 는 /app 이 된다(backend/app/config.py 기준 parents[2]).
WORKDIR /app/backend
ENV DEPLOYMENT_NAME=sepolia DATABASE_URL=sqlite:////data/safejeonse.db
RUN mkdir -p /data
# 주의: Fly.io 볼륨은 root 소유로 마운트되므로 비root 사용자로는 /data 에 SQLite 를 쓸 수 없다. 데모 규모이므로 root 로 실행한다.
# (운영 수준이라면 entrypoint 에서 chown 후 권한을 낮추거나 관리형 Postgres 를 쓴다)
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=4).status==200 else 1)"
# 어댑터(Heartbeat)와 인덱서가 프로세스 안에서 돌아가므로 워커는 반드시 1개여야 한다.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
