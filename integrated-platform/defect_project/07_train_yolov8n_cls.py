from ultralytics import YOLO
import os

# =========================
# 1. 路径配置
# =========================
DATA_DIR = r"E:\defect_project\cls_dataset"

# 不用 .pt 预训练权重，改用 YAML 结构
MODEL_CFG = "yolov8n-cls.yaml"

# 训练输出目录
PROJECT_DIR = r"E:\defect_project\cls_runs"
RUN_NAME = "yolov8n_cls_ok_crack"

# =========================
# 2. 训练参数
# =========================
EPOCHS = 50
IMGSZ = 224
BATCH = 8
DEVICE = 0   # 没有 GPU 就改成 "cpu"

def main():
    if not os.path.exists(DATA_DIR):
        raise FileNotFoundError(f"分类数据集目录不存在: {DATA_DIR}")

    model = YOLO(MODEL_CFG)

    results = model.train(
        data=DATA_DIR,
        epochs=EPOCHS,
        imgsz=IMGSZ,
        batch=BATCH,
        device=DEVICE,
        project=PROJECT_DIR,
        name=RUN_NAME,
        verbose=True
    )

    print("\n===== 07 训练完成 =====")
    print(f"数据集: {DATA_DIR}")
    print(f"模型配置: {MODEL_CFG}")
    print(f"输出目录: {os.path.join(PROJECT_DIR, RUN_NAME)}")
    print("训练结果已保存。")

if __name__ == "__main__":
    main()