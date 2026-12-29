FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app \
    MPLCONFIGDIR=/tmp/matplotlib \
    DISPLAY=:1 \
    RESOLUTION=1600x900x24

# Everything the app needs lives INSIDE this image - nothing has to be installed on the host computer.
#  - Tk runtime + a virtual screen (Xvfb) + window manager + VNC -> browser (noVNC)
#  - libgomp1: the OpenMP runtime that XGBoost needs (python:slim does not include it)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libtk8.6 libtcl8.6 \
        libgomp1 \
        xvfb x11vnc fluxbox novnc websockify \
        fonts-dejavu-core fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

COPY docker/fonts.conf /etc/fonts/local.conf

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Fail the build early (with a clear error) if ANY library is missing: Tk, the scientific stack,
# and XGBoost (the fit() call really loads its native library, so a missing libgomp shows up here
# instead of as silently missing dashboard tabs later).
# Also strip Windows line endings from the shell script.
RUN python -c "import tkinter, numpy, pandas, scipy, sklearn, matplotlib, openpyxl, xlrd, pyxlsb, xgboost; \
from xgboost import XGBRegressor; XGBRegressor(n_estimators=1).fit([[0.0],[1.0],[2.0]], [0.0,1.0,2.0]); \
print('All libraries present')" \
    && sed -i 's/\r$//' docker/start.sh \
    && chmod +x docker/start.sh

EXPOSE 6080
CMD ["/app/docker/start.sh"]
