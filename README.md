# 民灯期 · 城市临展仿木壁灯改用罩片复测

珠河临展有两个独立物业签域，灯具台账由一名主管和三名展务技师维护。旧 `珠河壁灯罩片换批表.csv` 汇总颜色、试照和验收号。相似颜色的批料容易混领，照度均值掩盖边部，另一签域的实测信号不能用作本户验收。民灯期保存签域灯座、罩料版本及分位预估，与真实同位、同批查验后形成批准记录。所有运行数据为合成演示。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://localhost:18648/health
```

网关 18648、FastAPI 19648、PostgreSQL 18148。同 Python worker、Redis 共五服务。OpenAPI 在 `/openapi.json`，业务在 `backend/domain/`，表在 `backend/migrations/`。本机装依赖并配置 `PROJECT_ID`、`DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后运行 API 与 `python -m core.queue_worker`。seed 有两户灯位、同色和异色罩料、128 组联合参考。MIT License。

通过 `/auth/login` 获取 JWT Bearer。主管 `admin / admin-wangxu-demo` 维护批次及签收。技师 `operator / operator-wangxu-demo` 申请投影区间和实际试装。观察员 `viewer / viewer-wangxu-demo` 核看签台账。

## 展务流程

1. 08:30 取甲户 `LIGHT-A` 3000K、18 mm 间距及两项最低值。
2. 08:45 拿冷色 `SHADE-COOL-1` 试提工单，色温不相符会退回。
3. 09:00 对有效仿木罩料请求侧边可见率与照度三个分位。
4. 09:20 低分位未过门槛的深色样不进入安装。
5. 09:35 用第一批建立换片单，而批次更新后旧单不得签收。
6. 10:00 依据第二批实物罩片在甲户实际试照，确认乙户灯位材料被拒。
7. 10:15 记录原位最低照度与实物罩片号，主管复核验收号后签收本批。

## 掉签罩片找回批号

`POST /shade-trials` 为一片掉签罩片开一次试照（限 360 秒）。候选批次按签域灯座色温和灯架规格筛选，附带台账出现频率、各档留样照度 `[min_lux, max_lux]` 与试照用时。每次 `POST /shade-trials/{id}/readings` 塞入一条 `{client_ref, grade_code, lux, observed_at}` 读数，响应即给出候选批、其后验占比、各档留样范围、已用时与下一档建议（按每秒信息增益挑档，先试没试过的档，可同档复照，每档至多两轮）。

判定口径：每条读数最多按一次误读打折，某批若有两条读不进去即出局；读完后只剩一批说得通才认批。常见批先验高、常一档即认；少见批只多拉一档辨清。若连一次误读都解释不了任何批，或余时不够再辨，即转人工（`status=manual`）。`client_ref` 在本次试照内唯一，断网后回传的原读数归原次试照，重试同一 `client_ref` 返回 `duplicate=true` 并复用原结论，不重复计次。

认回批号用 `POST /shade-trials/{id}/label {label_ref}` 补标签。补签只还原批号，`replacement_releases` 仍要同位、同批的原位实测签收；现场实物罩片号与找回标签不符时签收直接拒绝。

算法对透光、雾度、边圈、灯架间距与光源测量分别拟合可见率和最低照度的梯度提升分位回归。返回按分位单调排序的 P10、P50、P90 情景和样本摘要。两项 P10 都过性能门槛才立单，现场两项实测继续核对。灯座规格枚举和批次状态在 `fixtures.py`、`shades.py`、`orders.py` 和迁移定义。
