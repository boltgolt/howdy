# Howdy v2.6.1 + 표정 챌린지 데모/테스트 이미지
# v2.6.1의 pam.py는 python2용 libpam-python이 필요해서 ubuntu:20.04 사용
FROM ubuntu:20.04

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=Asia/Seoul \
    PYTHONDONTWRITEBYTECODE=1

# 1) 시스템 패키지 (debian/control의 Depends 기준 + sudo)
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-pip python3-setuptools \
        libpam-python sudo \
        v4l-utils wget bzip2 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 2) 파이썬 패키지 (Python 3.8에서 설치되는 버전으로 고정)
#    dlib-bin = 미리 빌드된 dlib (소스 빌드 없이 바로 설치, import dlib 동일)
RUN pip3 install --no-cache-dir --upgrade "pip<25" \
    && pip3 install --no-cache-dir \
        "numpy<1.25" \
        "opencv-python-headless==4.10.0.84" \
        "pytest<8.4" \
        "dlib-bin==19.24.6"

# 3) 얼굴 모델 다운로드 (Howdy 기본 3개 + 표정용 68점 모델)
#    코드보다 먼저 받아서, 코드만 바꿨을 때 다시 받지 않게 함
ARG MODELS_URL=https://github.com/davisking/dlib-models/raw/master
RUN mkdir -p /lib/security/howdy/dlib-data \
    && cd /lib/security/howdy/dlib-data \
    && for f in dlib_face_recognition_resnet_model_v1 \
                mmod_human_face_detector \
                shape_predictor_5_face_landmarks \
                shape_predictor_68_face_landmarks; do \
         wget -q --tries 5 "$MODELS_URL/$f.dat.bz2" && bzip2 -d -f "$f.dat.bz2"; \
       done

# 4) 우리 코드 복사 → Howdy 설치 경로
COPY src/ /lib/security/howdy/
COPY tools/ /opt/howdy-tools/

# 5) 설정 + CLI + PAM 연결
#    - 웹캠 경로를 /dev/video0으로 (원본 기본값은 none)
#    - 권한은 debian/postinst와 동일하게
#    - 컨테이너 안 sudo에만 Howdy 연결 (호스트 PAM은 안 건드림)
RUN sed -i 's|^device_path = .*|device_path = /dev/video0|' /lib/security/howdy/config.ini \
    && chmod -R 744 /lib/security/howdy \
    && chmod 755 /lib/security/howdy /lib/security/howdy/cli.py \
    && chmod -R 755 /lib/security/howdy/cli \
    && ln -sf /lib/security/howdy/cli.py /usr/local/bin/howdy \
    && sed -i '/@include common-auth/i auth sufficient pam_python.so /lib/security/howdy/pam.py' /etc/pam.d/sudo

# 6) 데모 사용자 (비번 demo, sudo·video 그룹)
RUN useradd -m -s /bin/bash -G sudo,video demo \
    && echo "demo:demo" | chpasswd

USER demo
WORKDIR /home/demo
CMD ["bash"]
