import streamlit as st
import akshare as ak
import pandas as pd
import datetime
import time # 引入时间库用于重试等待
from pyecharts import options as opts
from pyecharts.charts import Kline, Line, Bar, Grid
from streamlit.components.v1 import html

# ==========================================
# 1. 数据服务层 (Data Service)
# ==========================================
class DataService:
    @staticmethod
    def get_stock_data(symbol, start_date, end_date):
        """获取A股历史行情数据 (含灾备切换机制)"""
        
        # 转换日期格式 (YYYYMMDD -> YYYY-MM-DD) 用于某些备用接口
        date_fmt = f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:]}"
        
        # --- 方案A: 东方财富接口 (数据最全，首选) ---
        for i in range(3): # 重试3次
            try:
                # adjust="qfq" 表示前复权
                df = ak.stock_zh_a_hist(symbol=symbol, period="daily", start_date=start_date, end_date=end_date, adjust="qfq")
                if not df.empty:
                    df.rename(columns={'日期': 'Date', '开盘': 'Open', '收盘': 'Close', '最高': 'High', '最低': 'Low', '成交量': 'Volume'}, inplace=True)
                    df['Date'] = pd.to_datetime(df['Date']).dt.strftime('%Y-%m-%d')
                    return df
            except Exception as e:
                print(f"方案A (尝试 {i+1}/3) 失败: {e}")
                time.sleep(1) # 等待1秒再次请求

        # --- 方案B: 新浪财经接口 (备用，抗封锁能力强) ---
        print("正在切换到备用数据源 (Sina)...")
        try:
            # 新浪接口通常需要加市场前缀，尝试自动判断
            prefix = "sh" if symbol.startswith('6') else "sz"
            symbol_sina = prefix + symbol
            
            df = ak.stock_zh_a_daily(symbol=symbol_sina, start_date=start_date, end_date=end_date, adjust="qfq")
            if not df.empty:
                # 新浪返回的列名通常已经是英文，或者需要微调，这里做标准化处理
                # 假设返回: date, open, high, low, close, volume
                df.rename(columns={'date': 'Date', 'open': 'Open', 'close': 'Close', 'high': 'High', 'low': 'Low', 'volume': 'Volume'}, inplace=True)
                df['Date'] = pd.to_datetime(df['Date']).dt.strftime('%Y-%m-%d')
                return df
        except Exception as e:
            st.error(f"备用数据源也无法获取数据: {e}")

        return pd.DataFrame()

    @staticmethod
    def get_stock_news(symbol):
        """获取个股新闻"""
        try:
            return ak.stock_news_em(symbol=symbol).head(10)
        except:
            return pd.DataFrame()

    @staticmethod
    def get_capital_flow(symbol):
        """获取资金流"""
        try:
            df = ak.stock_individual_fund_flow(stock=symbol, market="sh" if symbol.startswith('6') else "sz")
            return df.sort_values('日期', ascending=False).head(30)
        except:
            return pd.DataFrame()

    @staticmethod
    def get_stock_info(symbol):
        """获取基本信息"""
        try:
            return ak.stock_individual_info_em(symbol=symbol)
        except:
            return pd.DataFrame()

# ==========================================
# 2. 分析核心层 (Analyzer)
# ==========================================
class Analyzer:
    @staticmethod
    def calculate_indicators(df):
        """计算技术指标: MA, MACD"""
        if df.empty:
            return df
        
        # 移动平均线
        df['MA5'] = df['Close'].rolling(5).mean()
        df['MA20'] = df['Close'].rolling(20).mean()
        
        # MACD 计算
        exp12 = df['Close'].ewm(span=12, adjust=False).mean()
        exp26 = df['Close'].ewm(span=26, adjust=False).mean()
        df['DIFF'] = exp12 - exp26
        df['DEA'] = df['DIFF'].ewm(span=9, adjust=False).mean()
        df['MACD'] = 2 * (df['DIFF'] - df['DEA'])
        
        return df

    @staticmethod
    def generate_signal(df):
        """生成简易买卖建议 (基于均线和MACD策略)"""
        if df.empty or len(df) < 2:
            return "数据不足", "无"

        last_row = df.iloc[-1]
        prev_row = df.iloc[-2]
        
        signal = "观望"
        reason = "趋势不明朗"
        
        # 策略1: 简单均线金叉 (5日穿过20日)
        if prev_row['MA5'] < prev_row['MA20'] and last_row['MA5'] > last_row['MA20']:
            signal = "买入"
            reason = "MA5上穿MA20 (金叉)"
        # 策略2: MACD金叉
        elif prev_row['DIFF'] < prev_row['DEA'] and last_row['DIFF'] > last_row['DEA'] and last_row['DIFF'] < 0:
            signal = "强烈买入"
            reason = "MACD低位金叉"
        # 策略3: 死叉卖出
        elif prev_row['MA5'] > prev_row['MA20'] and last_row['MA5'] < last_row['MA20']:
            signal = "卖出"
            reason = "MA5下穿MA20 (死叉)"
            
        return signal, reason

# ==========================================
# 3. 可视化层 (Visualizer)
# ==========================================
class Visualizer:
    @staticmethod
    def draw_charts(df, symbol):
        """绘制 K线 + 成交量 + MACD 组合图"""
        dates = df['Date'].tolist()
        data_k = df[['Open', 'Close', 'Low', 'High']].values.tolist()
        
        # 1. K线主图
        kline = (
            Kline()
            .add_xaxis(dates)
            .add_yaxis(
                "K线",
                data_k,
                itemstyle_opts=opts.ItemStyleOpts(color="#ec0000", color0="#00da3c"),
            )
            .set_global_opts(
                title_opts=opts.TitleOpts(title=f"股票 {symbol} 技术分析"),
                xaxis_opts=opts.AxisOpts(is_scale=True),
                yaxis_opts=opts.AxisOpts(
                    is_scale=True,
                    splitarea_opts=opts.SplitAreaOpts(is_show=True, areastyle_opts=opts.AreaStyleOpts(opacity=1)),
                ),
                datazoom_opts=[opts.DataZoomOpts(type_="inside"), opts.DataZoomOpts(type_="slider")],
                tooltip_opts=opts.TooltipOpts(trigger="axis", axis_pointer_type="cross"),
            )
        )
        
        # 均线
        line_ma = (
            Line()
            .add_xaxis(dates)
            .add_yaxis("MA5", df['MA5'].tolist(), is_smooth=True, label_opts=opts.LabelOpts(is_show=False))
            .add_yaxis("MA20", df['MA20'].tolist(), is_smooth=True, label_opts=opts.LabelOpts(is_show=False))
            .set_series_opts(label_opts=opts.LabelOpts(is_show=False))
        )
        kline.overlap(line_ma)

        # 2. 成交量图
        bar_vol = (
            Bar()
            .add_xaxis(dates)
            .add_yaxis("成交量", df['Volume'].tolist(), label_opts=opts.LabelOpts(is_show=False))
            .set_global_opts(
                yaxis_opts=opts.AxisOpts(axislabel_opts=opts.LabelOpts(is_show=False)),
                legend_opts=opts.LegendOpts(is_show=False),
            )
        )

        # 3. MACD图
        bar_macd = (
            Bar()
            .add_xaxis(dates)
            .add_yaxis("MACD", df['MACD'].tolist(), label_opts=opts.LabelOpts(is_show=False))
            .set_global_opts(
                yaxis_opts=opts.AxisOpts(axislabel_opts=opts.LabelOpts(is_show=False)),
                legend_opts=opts.LegendOpts(is_show=False),
            )
        )
        line_diff_dea = (
            Line()
            .add_xaxis(dates)
            .add_yaxis("DIFF", df['DIFF'].tolist(), label_opts=opts.LabelOpts(is_show=False))
            .add_yaxis("DEA", df['DEA'].tolist(), label_opts=opts.LabelOpts(is_show=False))
            .set_series_opts(label_opts=opts.LabelOpts(is_show=False))
        )
        bar_macd.overlap(line_diff_dea)

        # 布局 Grid
        grid_chart = Grid(init_opts=opts.InitOpts(width="100%", height="800px"))
        grid_chart.add(kline, grid_opts=opts.GridOpts(pos_left="3%", pos_right="1%", height="50%"))
        grid_chart.add(bar_vol, grid_opts=opts.GridOpts(pos_left="3%", pos_right="1%", pos_top="60%", height="15%"))
        grid_chart.add(bar_macd, grid_opts=opts.GridOpts(pos_left="3%", pos_right="1%", pos_top="80%", height="15%"))
        
        return grid_chart

# ==========================================
# 4. 主程序入口 (Main App)
# ==========================================
def main():
    st.set_page_config(page_title="智能股票分析系统", layout="wide")
    st.title("📈 智能股票分析驾驶舱")
    
    # 侧边栏输入
    with st.sidebar:
        st.header("参数设置")
        symbol = st.text_input("输入股票代码 (如 600519)", value="600519")
        days = st.slider("分析天数", 100, 1000, 365)
        
        end_date = datetime.datetime.now().strftime("%Y%m%d")
        start_date = (datetime.datetime.now() - datetime.timedelta(days=days)).strftime("%Y%m%d")
        
        run_btn = st.button("开始分析")

    if run_btn:
        with st.spinner('正在从交易所获取数据...'):
            # 1. 获取基础数据
            df = DataService.get_stock_data(symbol, start_date, end_date)
            
            if df.empty:
                st.error("未找到该股票数据，请检查代码是否正确（例如：600519）。")
                return

            # 2. 计算指标
            df = Analyzer.calculate_indicators(df)
            
            # 3. 基础信息展示
            info_df = DataService.get_stock_info(symbol)
            if not info_df.empty:
                st.subheader(f"🏢 {symbol} 公司概况")
                # 将info转为字典展示
                try:
                    # 不同接口返回格式可能不同，这里做简单处理
                    val_dict = info_df.set_index('item')['value'].to_dict()
                    col1, col2, col3, col4 = st.columns(4)
                    col1.metric("总市值", val_dict.get('总市值', 'N/A'))
                    col2.metric("行业", val_dict.get('行业', 'N/A'))
                    col3.metric("市盈率", val_dict.get('市盈率', 'N/A'))
                    col4.metric("最新价", df.iloc[-1]['Close'])
                except:
                    st.write(info_df)

            # 4. 生成买卖建议
            signal, reason = Analyzer.generate_signal(df)
            st.subheader("💡 智能决策建议")
            
            color = "green" if signal == "买入" or signal == "强烈买入" else "red" if signal == "卖出" else "gray"
            st.markdown(f"""
            <div style="padding: 20px; background-color: #f0f2f6; border-radius: 10px; border-left: 5px solid {color};">
                <h3 style="color: {color}; margin:0;">建议操作：{signal}</h3>
                <p style="margin-top:10px; font-size:16px;"><b>分析逻辑：</b> {reason}</p>
                <p style="font-size:12px; color: #666;">*免责声明：本系统基于技术指标生成信号，仅供参考，不构成投资建议。</p>
            </div>
            """, unsafe_allow_html=True)

            # 5. 图表展示
            st.subheader("📊 K线与技术指标 (MACD/Volume)")
            chart = Visualizer.draw_charts(df, symbol)
            # Pyecharts 渲染到 Streamlit
            html(chart.render_embed(), height=800)

            # 6. 资金与消息面
            col_news, col_fund = st.columns(2)
            
            with col_news:
                st.subheader("📰 市场消息与公告")
                news = DataService.get_stock_news(symbol)
                if not news.empty:
                    for idx, row in news.iterrows():
                        # 根据接口返回字段调整
                        title = row.get('title', row.get('新闻标题', '无标题'))
                        date = row.get('publish_time', row.get('发布时间', ''))
                        st.markdown(f"**[{date}]** {title}")
                        st.divider()
                else:
                    st.info("暂无最新消息")

            with col_fund:
                st.subheader("💰 资金流向 (主力/散户)")
                fund_df = DataService.get_capital_flow(symbol)
                if not fund_df.empty:
                    # 简单处理资金流展示
                    st.dataframe(fund_df, height=400)
                    # 如果有主力净流入字段，可以做个简单的柱状图
                    if '主力净流入' in fund_df.columns:
                        st.bar_chart(fund_df.set_index('日期')['主力净流入'])
                else:
                    st.info("暂无资金流向数据")

if __name__ == "__main__":
    main()