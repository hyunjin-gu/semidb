-- =====================================================================
-- 반도체 제조장비 예약 및 운영 관리 시스템 — 스키마 (PostgreSQL 16)
-- 실행: psql -v ON_ERROR_STOP=1 -f sql/schema.sql
-- (lab_note 등 이 파일에 없는 테이블은 건드리지 않는다)
-- 여러 번 실행해도 같은 상태가 되도록 기존 객체를 먼저 지운다.
-- =====================================================================

DROP TABLE IF EXISTS equipment_status_history, operation_log, maintenance,
                     reservation, operator_qualification, equipment,
                     equipment_type, app_user CASCADE;

-- 시간 구간 겹침 금지(EXCLUDE)에 equipment_id(=) 조건을 함께 쓰기 위해 필요
CREATE EXTENSION IF NOT EXISTS btree_gist;
-- 비밀번호 해시(crypt, gen_salt)
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------------
-- 1. 사용자
-- ---------------------------------------------------------------------
CREATE TABLE app_user (
    user_id        SERIAL       PRIMARY KEY,
    login_id       VARCHAR(30)  NOT NULL UNIQUE,
    password_hash  TEXT         NOT NULL,                 -- bcrypt 해시, 평문 저장 금지
    name           VARCHAR(50)  NOT NULL,
    role           VARCHAR(10)  NOT NULL
                   CHECK (role IN ('OPERATOR', 'ENGINEER', 'ADMIN')),
    department     VARCHAR(50),
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- 2. 장비 종류 (Etcher, CVD, PVD …)
-- ---------------------------------------------------------------------
CREATE TABLE equipment_type (
    type_code    VARCHAR(10)  PRIMARY KEY,                -- 예: ETCH, CVD, PVD
    type_name    VARCHAR(50)  NOT NULL UNIQUE,
    description  TEXT
);

-- ---------------------------------------------------------------------
-- 3. 장비
-- ---------------------------------------------------------------------
CREATE TABLE equipment (
    equipment_id    SERIAL       PRIMARY KEY,
    equipment_code  VARCHAR(20)  NOT NULL UNIQUE,         -- 예: ETCH-01
    type_code       VARCHAR(10)  NOT NULL REFERENCES equipment_type(type_code),
    name            VARCHAR(100) NOT NULL,
    location        VARCHAR(30)  NOT NULL,                -- 예: FAB1-BAY3
    status          VARCHAR(12)  NOT NULL DEFAULT 'IDLE'
                    CHECK (status IN ('IDLE', 'RUNNING', 'MAINTENANCE', 'DOWN')),
    installed_at    DATE         NOT NULL,
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- 3-1. 작업자 장비 사용 자격 (사용자 ↔ 장비 종류 다대다)
--      교육을 이수해 자격이 유효한 장비 종류만 예약·가동할 수 있다. 갱신 이력을 행으로 보존한다.
-- ---------------------------------------------------------------------
CREATE TABLE operator_qualification (
    user_id       INT          NOT NULL REFERENCES app_user(user_id),
    type_code     VARCHAR(10)  NOT NULL REFERENCES equipment_type(type_code),
    certified_at  DATE         NOT NULL,                  -- 자격 취득(갱신)일
    expires_at    DATE         NOT NULL,                  -- 만료일(이 날까지 유효)
    certified_by  INT          NOT NULL REFERENCES app_user(user_id),  -- 등록한 관리자

    -- 갱신하면 새 행이 생기므로 과거 자격 기간이 이력으로 남는다
    PRIMARY KEY (user_id, type_code, certified_at),
    CONSTRAINT ck_qualification_period CHECK (expires_at > certified_at),
    -- 같은 사용자·장비 종류의 자격 기간은 겹칠 수 없다 (이어 붙이는 갱신은 가능)
    CONSTRAINT ex_qualification_no_overlap
        EXCLUDE USING gist (
            user_id   WITH =,
            type_code WITH =,
            daterange(certified_at, expires_at, '[]') WITH &&
        )
);

-- ---------------------------------------------------------------------
-- 4. 유지보수 (예약이 원인 유지보수를 참조하므로 예약보다 먼저 만든다)
--    SCHEDULED(예정) → IN_PROGRESS(진행) → DONE(완료) / SCHEDULED → CANCELLED(예정 취소)
--    planned_* = 계획 구간, start_at·end_at = 실제 시각(시작 전·완료 전에는 NULL)
-- ---------------------------------------------------------------------
CREATE TABLE maintenance (
    maintenance_id    SERIAL       PRIMARY KEY,
    equipment_id      INT          NOT NULL REFERENCES equipment(equipment_id),
    engineer_id       INT          NOT NULL REFERENCES app_user(user_id),
    maint_type        VARCHAR(12)  NOT NULL
                      CHECK (maint_type IN ('PM', 'REPAIR', 'INSPECTION')),
    description       VARCHAR(300) NOT NULL,
    planned_start_at  TIMESTAMPTZ  NOT NULL,
    planned_end_at    TIMESTAMPTZ  NOT NULL,
    start_at          TIMESTAMPTZ,
    end_at            TIMESTAMPTZ,
    status            VARCHAR(12)  NOT NULL DEFAULT 'SCHEDULED'
                      CHECK (status IN ('SCHEDULED', 'IN_PROGRESS', 'DONE', 'CANCELLED')),

    -- 예약의 복합 FK(cancelled_by_maintenance_id, equipment_id)가 참조하는 대상
    CONSTRAINT uq_maintenance_equipment UNIQUE (maintenance_id, equipment_id),
    CONSTRAINT ck_maintenance_plan CHECK (planned_end_at > planned_start_at),
    CONSTRAINT ck_maintenance_end  CHECK (end_at IS NULL OR end_at > start_at),
    -- 상태와 실제 시각은 함께 움직인다
    CONSTRAINT ck_maintenance_start_state
        CHECK ((start_at IS NOT NULL) = (status IN ('IN_PROGRESS', 'DONE'))),
    CONSTRAINT ck_maintenance_end_state
        CHECK ((end_at IS NOT NULL) = (status = 'DONE')),
    -- 같은 장비의 예정 유지보수끼리는 계획 구간이 겹칠 수 없다
    CONSTRAINT ex_maintenance_scheduled_no_overlap
        EXCLUDE USING gist (
            equipment_id WITH =,
            tstzrange(planned_start_at, planned_end_at, '[)') WITH &&
        ) WHERE (status = 'SCHEDULED')
);

-- ---------------------------------------------------------------------
-- 5. 예약
-- ---------------------------------------------------------------------
CREATE TABLE reservation (
    reservation_id  SERIAL       PRIMARY KEY,
    equipment_id    INT          NOT NULL REFERENCES equipment(equipment_id),
    user_id         INT          NOT NULL REFERENCES app_user(user_id),
    start_at        TIMESTAMPTZ  NOT NULL,
    end_at          TIMESTAMPTZ  NOT NULL,
    purpose         VARCHAR(200) NOT NULL,
    status          VARCHAR(10)  NOT NULL DEFAULT 'PENDING'
                    CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED', 'COMPLETED')),
    reviewed_by     INT          REFERENCES app_user(user_id),   -- 승인·반려한 관리자
    reviewed_at     TIMESTAMPTZ,                                 -- 승인·반려 시각
    cancelled_by    INT          REFERENCES app_user(user_id),   -- 취소한 사용자
    cancelled_by_maintenance_id INT,                             -- 자동 취소의 원인 유지보수
    cancel_reason   VARCHAR(200),                                -- 반려·취소 사유
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),

    CONSTRAINT ck_reservation_time
        CHECK (end_at > start_at),
    CONSTRAINT ck_reservation_max_duration
        CHECK (end_at - start_at <= INTERVAL '12 hours'),
    -- 반려·취소는 사유 필수
    CONSTRAINT ck_reservation_reason
        CHECK (status NOT IN ('CANCELLED', 'REJECTED') OR cancel_reason IS NOT NULL),
    -- 승인·반려·완료는 처리자와 처리 시각이 있어야 하고, 대기 상태에는 없다
    CONSTRAINT ck_reservation_review
        CHECK ((status NOT IN ('APPROVED', 'COMPLETED', 'REJECTED')
                OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
           AND (status <> 'PENDING' OR (reviewed_by IS NULL AND reviewed_at IS NULL))),
    -- 취소된 예약은 취소한 사람(본인·관리자) 또는 원인 유지보수 중 정확히 하나가 있다
    CONSTRAINT ck_reservation_cancel_actor
        CHECK (num_nonnulls(cancelled_by, cancelled_by_maintenance_id)
               = (status = 'CANCELLED')::int),
    -- 자동 취소의 원인 유지보수는 같은 장비의 것이어야 한다 (복합 FK)
    CONSTRAINT fk_reservation_cancel_maintenance
        FOREIGN KEY (cancelled_by_maintenance_id, equipment_id)
        REFERENCES maintenance (maintenance_id, equipment_id),
    -- 같은 장비에서 '대기·승인' 상태 예약끼리는 시간이 겹칠 수 없다 (중복 예약의 최종 방어선)
    CONSTRAINT ex_reservation_no_overlap
        EXCLUDE USING gist (
            equipment_id WITH =,
            tstzrange(start_at, end_at, '[)') WITH &&
        ) WHERE (status IN ('PENDING', 'APPROVED'))
);

-- ---------------------------------------------------------------------
-- 6. 가동 이력 (예약 1건당 가동 기록 최대 1건)
-- ---------------------------------------------------------------------
CREATE TABLE operation_log (
    operation_id    SERIAL       PRIMARY KEY,
    reservation_id  INT          NOT NULL UNIQUE REFERENCES reservation(reservation_id),
    started_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    ended_at        TIMESTAMPTZ,                          -- NULL = 가동 중
    wafer_count     INT          CHECK (wafer_count >= 0),
    result          VARCHAR(10)  CHECK (result IN ('NORMAL', 'ABORTED')),
    note            VARCHAR(200),

    CONSTRAINT ck_operation_time
        CHECK (ended_at IS NULL OR ended_at > started_at),
    -- 종료 시각·결과는 함께 채워진다
    CONSTRAINT ck_operation_end_fields
        CHECK ((ended_at IS NULL) = (result IS NULL))
);

-- ---------------------------------------------------------------------
-- 7. 장비 상태 변경 이력
-- ---------------------------------------------------------------------
CREATE TABLE equipment_status_history (
    history_id    BIGSERIAL    PRIMARY KEY,
    equipment_id  INT          NOT NULL REFERENCES equipment(equipment_id),
    old_status    VARCHAR(12)  NOT NULL,
    new_status    VARCHAR(12)  NOT NULL,
    changed_by    INT          NOT NULL REFERENCES app_user(user_id),
    changed_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    reason        VARCHAR(200),

    CONSTRAINT ck_history_status_changed CHECK (old_status <> new_status),
    CONSTRAINT ck_history_status_values  CHECK (
        old_status IN ('IDLE', 'RUNNING', 'MAINTENANCE', 'DOWN') AND
        new_status IN ('IDLE', 'RUNNING', 'MAINTENANCE', 'DOWN'))
);

-- =====================================================================
-- 인덱스 (PK·UNIQUE·EXCLUDE가 만드는 인덱스 외)
-- =====================================================================
-- 장비 한 대에 진행 중인 유지보수는 1건만
CREATE UNIQUE INDEX uq_maintenance_in_progress
    ON maintenance (equipment_id) WHERE status = 'IN_PROGRESS';

-- 사용자별 예약·사용 내역 (최신순)
CREATE INDEX idx_reservation_user_start
    ON reservation (user_id, start_at DESC);

-- 장비별 예약 현황·사용 이력 (최신순)
CREATE INDEX idx_reservation_equipment_start
    ON reservation (equipment_id, start_at DESC);

-- 승인 대기 목록 (전체 예약 중 일부만 PENDING이므로 부분 인덱스)
CREATE INDEX idx_reservation_pending
    ON reservation (created_at) WHERE status = 'PENDING';

-- 기간별 사용 통계
CREATE INDEX idx_operation_started_at
    ON operation_log (started_at);

-- 장비별 유지보수 이력 (예정 포함: 계획 시작 기준)
CREATE INDEX idx_maintenance_equipment_start
    ON maintenance (equipment_id, planned_start_at DESC);

-- 장비별 상태 변경 이력
CREATE INDEX idx_status_history_equipment
    ON equipment_status_history (equipment_id, changed_at DESC);

-- 장비 종류별 조회 (FK 컬럼)
CREATE INDEX idx_equipment_type
    ON equipment (type_code);

-- 자격 만료 예정 조회 (PK가 (user_id, type_code)라 만료일 검색은 별도 인덱스)
CREATE INDEX idx_qualification_expires
    ON operator_qualification (expires_at);
