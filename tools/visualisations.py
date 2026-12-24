import dash
import dash_bootstrap_components as dbc # For better layout and styling
from dash import dcc, html, Input, Output, State, callback
import plotly.express as px
import pandas as pd
import sqlite3
import os

# --- Configuration ---
DB_PATH = "main.db" # Make sure this points to your database file
APP_TITLE = "Exam Question Analysis Dashboard"

# --- Database Connection & Data Loading ---
def load_data(db_path=DB_PATH):
    """Loads data from the SQLite database using Pandas."""
    if not os.path.exists(db_path):
        print(f"Error: Database file not found at {db_path}")
        return pd.DataFrame() # Return empty DataFrame

    try:
        conn = sqlite3.connect(db_path)
        # Join questions with paper details
        query = """
        SELECT
            q.qn_id,
            q.question_no,
            q.module,
            q.iq,
            q.keywords,
            p.creator,
            p.yr,
            p.task,
            p.subject
        FROM questions q
        JOIN papers p ON q.paper_id = p.paper_id;
        """
        df = pd.read_sql_query(query, conn)
        conn.close()

        # Data Cleaning / Preparation
        df['module'] = pd.to_numeric(df['module'], errors='coerce').fillna(-1).astype(int) # Handle potential None/NaN -> -1 for 'Unclassified'
        df['iq'] = pd.to_numeric(df['iq'], errors='coerce').fillna(-1).astype(int)
        df['yr'] = pd.to_numeric(df['yr'], errors='coerce').fillna(0).astype(int) # Treat non-numeric years as 0 or handle differently?

        # Create combined IQ label for plotting, handle unclassified
        df['module_iq_label'] = df.apply(
            lambda row: f"Mod {row['module']} - IQ {row['iq']}" if row['module'] > 0 and row['iq'] > 0 else 'Unclassified',
            axis=1
        )
        df['module_label'] = df['module'].apply(lambda x: f"Module {x}" if x > 0 else 'Unclassified')

        print(f"Data loaded successfully: {len(df)} questions.")
        return df

    except sqlite3.Error as e:
        print(f"Database error: {e}")
        return pd.DataFrame()
    except Exception as e:
        print(f"An error occurred during data loading: {e}")
        return pd.DataFrame()

# --- Load Data Initially ---
df_full = load_data()

# --- Initialize Dash App ---
# Using Bootstrap for better styling and layout components
app = dash.Dash(__name__, external_stylesheets=[dbc.themes.BOOTSTRAP], title=APP_TITLE)
server = app.server # Expose server variable for potential deployment

# --- App Layout ---
app.layout = dbc.Container([
    dbc.Row(dbc.Col(html.H1(APP_TITLE, className="text-center text-primary mb-4"), width=12)), # Title

    dbc.Row([ # Filters Row
        dbc.Col([
            html.Label("Filter by Year:"),
            dcc.Dropdown(
                id='year-dropdown',
                options=[{'label': 'All Years', 'value': 'ALL'}] +
                        [{'label': str(yr), 'value': yr} for yr in sorted(df_full['yr'].astype(str).unique()) if yr != '0'], # Exclude 0 if it represents errors
                value='ALL', # Default value
                multi=True
            )
        ], width=4),
        dbc.Col([
            html.Label("Filter by Creator:"),
            dcc.Dropdown(
                id='creator-dropdown',
                options=[{'label': 'All Creators', 'value': 'ALL'}] +
                        [{'label': creator, 'value': creator} for creator in sorted(df_full['creator'].unique())],
                value='ALL',
                multi=True
            )
        ], width=4),
        dbc.Col([
            html.Label("Filter by Subject:"),
            dcc.Dropdown(
                id='subject-dropdown',
                options=[{'label': 'All Subjects', 'value': 'ALL'}] +
                        [{'label': subject, 'value': subject} for subject in sorted(df_full['subject'].unique())],
                value='ALL',
                multi=True
            )
        ], width=4),
    ], className="mb-4"),

    dbc.Row([ # Graphs Row 1
        dbc.Col([
            html.H4("Question Frequency by Module"),
            dcc.Graph(id='module-freq-chart')
        ], width=6),
        dbc.Col([
            html.H4("Question Frequency by Inquiry Question"),
            dcc.Graph(id='iq-freq-chart')
        ], width=6),
    ]),

    dbc.Row([ # Graphs Row 2
        dbc.Col([
            html.H4("Question Count by Year"),
            dcc.Graph(id='year-count-chart')
        ], width=6),
        dbc.Col([
            html.H4("Question Count by Creator"),
            dcc.Graph(id='creator-count-chart')
        ], width=6),
    ]),

    # Store the loaded data in the browser's session for callbacks
    # dcc.Store(id='data-store', data=df_full.to_json(date_format='iso', orient='split'))

], fluid=True) # Use fluid container for full width

# --- Callbacks ---
@app.callback(
    Output('module-freq-chart', 'figure'),
    Output('iq-freq-chart', 'figure'),
    Output('year-count-chart', 'figure'),
    Output('creator-count-chart', 'figure'),
    Input('year-dropdown', 'value'),
    Input('creator-dropdown', 'value'),
    Input('subject-dropdown', 'value'),
    # Input('data-store', 'data') # Input from the stored data
)
def update_graphs(selected_years, selected_creators, selected_subjects):

    # Filter dataframe based on selections
    # df = pd.read_json(stored_data, orient='split') # Load from store
    dff = df_full.copy() # Use the globally loaded data, make a copy for filtering

    # Apply filters - Handle 'ALL' selection and potential empty lists
    if selected_years and 'ALL' not in selected_years and selected_years != ['ALL']:
        # Ensure selected_years are integers if comparing with int column
        selected_years_int = [int(y) for y in selected_years if str(y).isdigit()]
        dff = dff[dff['yr'].isin(selected_years_int)]
    if selected_creators and 'ALL' not in selected_creators and selected_creators != ['ALL']:
        dff = dff[dff['creator'].isin(selected_creators)]
    if selected_subjects and 'ALL' not in selected_subjects and selected_subjects != ['ALL']:
        dff = dff[dff['subject'].isin(selected_subjects)]

    # --- Generate Figures ---

    # Module Frequency
    module_counts = dff['module_label'].value_counts().reset_index()
    module_counts.columns = ['Module', 'Count']
    fig_module = px.bar(module_counts, x='Module', y='Count', title="Module Frequency",
                        category_orders={"Module": sorted(dff['module_label'].unique())}, # Maintain order
                        labels={'Module': 'Module Label', 'Count': 'Number of Questions'})
    fig_module.update_layout(xaxis_tickangle=-45)


    # IQ Frequency
    iq_counts = dff['module_iq_label'].value_counts().reset_index()
    iq_counts.columns = ['IQ Label', 'Count']
     # Sort by module then IQ for better presentation
    iq_counts[['Mod', 'IQ']] = iq_counts['IQ Label'].str.extract(r'Mod (\d+).*IQ (\d+)', expand=True).fillna(-1).astype(int)
    iq_counts = iq_counts.sort_values(by=['Mod', 'IQ']).drop(columns=['Mod', 'IQ'])
    # Ensure 'Unclassified' is handled if present
    if 'Unclassified' in iq_counts['IQ Label'].tolist():
         iq_counts = pd.concat([iq_counts[iq_counts['IQ Label'] != 'Unclassified'], iq_counts[iq_counts['IQ Label'] == 'Unclassified']])

    fig_iq = px.bar(iq_counts, x='IQ Label', y='Count', title="Inquiry Question Frequency",
                    labels={'IQ Label': 'Module - IQ', 'Count': 'Number of Questions'})
    fig_iq.update_layout(xaxis_tickangle=-45)


    # Year Count (Filter out year 0 if it represents invalid data)
    year_counts = dff[dff['yr'] > 0]['yr'].value_counts().reset_index()
    year_counts.columns = ['Year', 'Count']
    fig_year = px.bar(year_counts.sort_values('Year'), x='Year', y='Count', title="Questions per Year",
                      labels={'Year': 'Year', 'Count': 'Number of Questions'})


    # Creator Count
    creator_counts = dff['creator'].value_counts().reset_index()
    creator_counts.columns = ['Creator', 'Count']
    fig_creator = px.bar(creator_counts.sort_values('Count', ascending=False), x='Creator', y='Count', title="Questions per Creator",
                         labels={'Creator': 'Creator', 'Count': 'Number of Questions'})
    fig_creator.update_layout(xaxis_tickangle=-45)


    return fig_module, fig_iq, fig_year, fig_creator

# --- Run the App ---
if __name__ == '__main__':
    if df_full.empty:
        print("Could not load data. Dashboard cannot start.")
    else:
        print("Starting Dash server...")
        app.run_server(debug=True) # debug=True allows auto-reloading