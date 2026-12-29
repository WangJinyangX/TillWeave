-- Synthetic integration setup only: invoked inside the uniquely labelled, tmpfs test DB.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL tw.tenant_id='a0000000-0000-0000-0000-000000000001';
INSERT INTO tw.store(tenant_id,region_id,code,name)
SELECT tenant_id,region_id,'S'||n,'S'||n||' 店' FROM tw.region CROSS JOIN generate_series(3,10) n
WHERE tenant_id=tw.current_tenant() AND code='E';
INSERT INTO tw.store_calendar
SELECT s.tenant_id,s.store_id,day,1,s.region_id,
       ARRAY[tstzrange((day+time '10:00') AT TIME ZONE 'Asia/Shanghai',
                       (day+time '22:00') AT TIME ZONE 'Asia/Shanghai')]
FROM tw.store s CROSS JOIN (VALUES(date '2026-12-01'),(date '2026-12-08')) d(day)
WHERE s.tenant_id=tw.current_tenant() AND s.code IN ('S3','S4','S5','S6','S7','S8','S9','S10');
INSERT INTO tw.account(login,password_hash)
SELECT 'coverage_'||n,a.password_hash FROM tw.account a CROSS JOIN (VALUES(5),(6),(10)) v(n) WHERE a.login='viewer';
INSERT INTO tw.member(tenant_id,account_id,role)
SELECT tw.current_tenant(),account_id,'ANALYST' FROM tw.account WHERE login IN ('coverage_5','coverage_6','coverage_10');
INSERT INTO tw.store_grant(tenant_id,account_id,store_id)
SELECT s.tenant_id,a.account_id,s.store_id FROM tw.store s CROSS JOIN tw.account a
JOIN (VALUES('coverage_5',5),('coverage_6',6),('coverage_10',10)) v(login,n) ON v.login=a.login
WHERE s.tenant_id=tw.current_tenant() AND
 (s.code IN ('A','B') OR s.code IN (SELECT 'S'||i FROM generate_series(3,v.n) i));
COMMIT;
