# 依赖清单说明

本仓库的课程示例代码按方向拆分为以下依赖文件，你可以只安装自己感兴趣方向所需的库，无需一次性全装。

| 文件 | 适用范围 | 说明 |
|------|----------|------|
| [data.txt](data.txt) | Phase 6 / Phase 8（Day 079–081, 101–105） | NumPy、Pandas、Matplotlib、Seaborn、Plotly、Excel |
| [ai.txt](ai.txt) | Phase 8（Day 106–125） | scikit-learn、PyTorch、jieba、LangChain、ONNX 等 |
| [web.txt](web.txt) | Phase 5 / Phase 6（Day 064–072, 085） | Requests、Flask、FastAPI、SQLAlchemy、Redis、PyMySQL、pytest |
| [crawler.txt](crawler.txt) | Phase 9（Day 126–145） | Requests、BeautifulSoup4、lxml、Scrapy、Selenium、Playwright |
| [security.txt](security.txt) | Phase 10（Day 146–165） | cryptography、PyJWT、mitmproxy、Scapy、pyshark |
| [devops.txt](devops.txt) | Phase 11（Day 166–185） | psutil、watchdog、paramiko、Fabric、APScheduler |

## 安装示例

```bash
# 推荐先创建虚拟环境
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 按需安装某个方向
pip install -r requirements/web.txt
```

> 说明：多数 Phase 1–4 课程以及标注了 `--self-test` 的脚本仅依赖 Python 标准库，可直接运行，无需安装第三方包。
