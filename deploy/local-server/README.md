# 로컬 서버 운영 가이드

GCP(Cloud Run, Cloud SQL, Cloud Scheduler, Cloud Tasks) 대신 자체 서버 1대에서 운영하는 구성이다.

| 구성 요소 | GCP | 로컬 서버 |
|---|---|---|
| 앱 | Cloud Run | Docker 컨테이너 `babba-api` (127.0.0.1:8080) |
| DB | Cloud SQL | 서버의 MySQL 8 |
| HTTPS | Cloud Run 기본 제공 | Nginx + certbot |
| 정기 작업 | Cloud Scheduler + Cloud Tasks | `/etc/cron.d/babba` |
| 배포 | GitHub Actions → Cloud Run | GitHub Actions self-hosted runner → `scripts/deploy.sh` |
| 백업 | Cloud SQL 자동 백업 | `scripts/backup-db.sh` (cron, 14일 보관) |

## 1. 서버 준비 (Ubuntu 22.04 이상)

```bash
sudo timedatectl set-timezone Asia/Seoul
sudo apt-get update
sudo apt-get install -y docker.io nginx certbot python3-certbot-nginx mysql-server jq curl git
sudo ufw allow 22 && sudo ufw allow 80 && sudo ufw allow 443 && sudo ufw enable
sudo mkdir -p /opt/babba /backup/babba
```

## 2. MySQL

`/etc/mysql/mysql.conf.d/mysqld.cnf` 에서 컨테이너가 접속할 수 있도록 Docker 브리지 주소까지만 연다 (외부 미노출).

```
bind-address = 127.0.0.1,172.17.0.1
```

```sql
CREATE DATABASE babba CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'babba_app'@'172.17.%' IDENTIFIED BY '<새 비밀번호>';
GRANT ALL PRIVILEGES ON babba.* TO 'babba_app'@'172.17.%';
```

백업용 접속 정보는 `/root/.my.cnf` (권한 600) 에 둔다.

```
[client]
user=root
password=<root 비밀번호>
```

### Cloud SQL 데이터 이전

Cloud SQL Auth Proxy 를 실행한 PC 에서 덤프한 뒤 서버에 복원한다.

```bash
cloud-sql-proxy astute-window-472313-g9:asia-northeast3:babba-db --port 3307 &
mysqldump -h 127.0.0.1 -P 3307 -u root -p --single-transaction --routines --triggers --set-gtid-purged=OFF babba > babba.sql
# 서버에서
mysql babba < babba.sql
mysql babba -e "SELECT version_num FROM alembic_version"   # 094 이상인지 확인
```

## 3. 환경 변수

```bash
sudo cp deploy/local-server/env.example /opt/babba/.env
sudo chmod 600 /opt/babba/.env
```

`DB_PASSWORD`, `SESSION_SECRET_KEY` (`openssl rand -hex 32`), `MAKESHOP_CLIENT_ID` / `MAKESHOP_CLIENT_SECRET` / `MAKESHOP_SHOP_UID` 를 채운다.
runner 사용자가 읽을 수 있어야 하므로 소유자를 runner 사용자로 바꾼다 (`sudo chown github-runner /opt/babba/.env`).

## 4. GitHub Actions self-hosted runner

```bash
sudo useradd -m -s /bin/bash github-runner
sudo usermod -aG docker github-runner
```

저장소 Settings → Actions → Runners → New self-hosted runner 의 안내대로 `github-runner` 계정에 설치한다.
`config.sh` 실행 시 라벨에 `babba-server` 를 추가하고, `sudo ./svc.sh install github-runner && sudo ./svc.sh start` 로 서비스 등록한다.

배포 워크플로가 cron/백업 스크립트를 설치할 수 있도록 해당 명령만 sudo 를 허용한다 (`sudo visudo -f /etc/sudoers.d/github-runner`).

```
github-runner ALL=(root) NOPASSWD: /usr/bin/install -m 644 deploy/local-server/cron/babba /etc/cron.d/babba, /usr/bin/install -m 755 deploy/local-server/scripts/backup-db.sh /opt/babba/backup-db.sh
```

**공개 저장소 주의**: 공개 저장소의 self-hosted runner 는 외부인의 PR 이 서버에서 코드를 실행할 위험이 있다.
저장소를 비공개로 전환하거나, 최소한 Settings → Actions → General 에서
"Require approval for all external contributors" 를 켜 둔다.

## 5. 첫 배포

runner 로 `Deploy to local server` 워크플로를 실행하거나 서버에서 직접 실행한다.

```bash
cd <저장소>
./deploy/local-server/scripts/deploy.sh
curl -fsS http://127.0.0.1:8080/ && echo OK
```

`deploy.sh` 는 이미지 빌드 → `alembic upgrade head` → 컨테이너 교체 → 헬스 체크 순서로 진행하고,
헬스 체크가 실패하면 직전 이미지로 되돌린다.

## 6. Nginx + HTTPS

```bash
sudo cp deploy/local-server/nginx/babba.conf /etc/nginx/sites-available/babba.conf
sudo sed -i 's/babba.example.com/<도메인>/' /etc/nginx/sites-available/babba.conf
sudo ln -s /etc/nginx/sites-available/babba.conf /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d <도메인>
```

`/tasks/`, `/api/batch/`, `/sync/` 경로는 인증이 없으므로 Nginx 에서 외부 접근을 막는다. cron 은 `127.0.0.1:8080` 으로 직접 호출한다.

메이크샵 개발자센터의 APP URL 을 `https://<도메인>/makeshop/install` 로 변경한다.

## 7. 정기 작업 (cron)

배포 워크플로가 `/etc/cron.d/babba` 와 `/opt/babba/backup-db.sh` 를 설치한다. 수동 설치는 다음과 같다.

```bash
sudo install -m 644 deploy/local-server/cron/babba /etc/cron.d/babba
sudo install -m 755 deploy/local-server/scripts/backup-db.sh /opt/babba/backup-db.sh
```

| 작업 | 시간 (KST) | 호출 |
|---|---|---|
| 메이크샵 동기화 | 매일 17:30 | `POST /tasks/sync/makeshop/trigger` (서버 내부 백그라운드 실행) |
| 일별 누적 정산 | 매일 21:00 | `POST /api/batch/settlement-daily-aggregation` |
| 월별 정산 | 매월 10일 09:00 | `POST /api/batch/settlement-monthly-aggregation` |
| DB 백업 | 매일 03:30 | `/opt/babba/backup-db.sh` |

전환 전에 `gcloud scheduler jobs list --location=asia-northeast3` 로 실제 스케줄과 일치하는지 확인한다.
백업 파일은 서버 밖(NAS, 다른 서버 등)에도 주기적으로 복사해 둔다.

## 8. 전환 순서

1. 로컬 서버에 위 1~7 을 구성하고 임시 도메인으로 관리자 화면·동기화·정산을 확인한다.
2. 전환 당일: Cloud Scheduler 작업 일시 중지 → 최종 덤프·복원 → DNS·메이크샵 APP URL 변경 → cron 활성화.
3. 1~2주 안정 운영 후 GCP 자원(Cloud Run, Cloud SQL, Scheduler, Tasks 큐, Artifact Registry, Workload Identity)과
   GitHub Secrets 의 GCP·DB 값을 정리한다.

## 운영 명령

```bash
docker logs -f babba-api                                   # 로그
docker restart babba-api                                   # 재시작
./deploy/local-server/scripts/run-oneoff.sh babba-api:latest alembic current
tail -f /var/log/babba-cron.log                            # 정기 작업 결과
```
