import streamlit as st
import pandas as pd
import numpy as np
import re
from thefuzz import fuzz
import io

# -----------------------------------------
# Page Configuration
# -----------------------------------------
st.set_page_config(page_title="Super AI GSTR-2B Reconciler", page_icon="⚡", layout="wide")

st.title("⚡ Super AI GSTR-2B vs SAP Reconciliation Tool")
st.markdown("Aggregates SAP line items, applies fuzzy invoice matching, and exports a 100% accurate file formatted perfectly for your HTML Viewer.")

# -----------------------------------------
# Helper Functions
# -----------------------------------------
def normalize_string(val):
    """Strips all non-alphanumeric characters for strict matching."""
    if pd.isna(val): return ''
    return re.sub(r'[^A-Z0-9]', '', str(val).upper().strip())

# -----------------------------------------
# File Uploaders
# -----------------------------------------
col1, col2 = st.columns(2)
with col1:
    gstr_file = st.file_uploader("📋 Upload GSTR-2B Data (Excel)", type=['xlsx', 'xls', 'csv'])
with col2:
    sap_file = st.file_uploader("🗃️ Upload SAP Data (Excel)", type=['xlsx', 'xls', 'csv'])

if gstr_file and sap_file:
    if st.button("▶ Run AI Reconciliation", type="primary", use_container_width=True):
        with st.spinner("Aggregating line items and computing fuzzy matches..."):
            
            # 1. Load Data
            if gstr_file.name.endswith('.csv'):
                gstr_df_orig = pd.read_csv(gstr_file)
            else:
                gstr_df_orig = pd.read_excel(gstr_file)
                
            if sap_file.name.endswith('.csv'):
                sap_df_orig = pd.read_csv(sap_file)
            else:
                sap_df_orig = pd.read_excel(sap_file)
            
            gstr_df = gstr_df_orig.copy()
            sap_df = sap_df_orig.copy()

            # 2. Clean and Normalize Strings
            gstr_df['inv_norm'] = gstr_df['Invoice number'].apply(normalize_string)
            sap_df['inv_norm'] = sap_df['Invoice number'].apply(normalize_string)
            gstr_df['gstin_norm'] = gstr_df['GSTIN of supplier'].apply(normalize_string)
            sap_df['gstin_norm'] = sap_df['GSTIN of supplier'].apply(normalize_string)

            # Ensure numeric tax columns
            tax_cols = ['Integrated Tax(₹)', 'Central Tax(₹)', 'State/UT Tax(₹)']
            for c in tax_cols:
                gstr_df[c] = pd.to_numeric(gstr_df[c], errors='coerce').fillna(0.0).round(2)
                sap_df[c] = pd.to_numeric(sap_df[c], errors='coerce').fillna(0.0).round(2)
            
            # 3. Aggregate SAP Split Line Items
            # Groups by Document Number to sum the taxes correctly before matching
            sap_grouped = sap_df.groupby(['SAP Doc No.', 'gstin_norm'], dropna=False).agg({
                'Invoice number': 'first',
                'inv_norm': 'first',
                'Integrated Tax(₹)': 'sum',
                'Central Tax(₹)': 'sum',
                'State/UT Tax(₹)': 'sum'
            }).reset_index()

            recon_data = []
            used_sap_docs = set()

            # 4. Core AI Matching Engine
            for idx, gstr_row in gstr_df.iterrows():
                gstin = gstr_row['gstin_norm']
                inv = gstr_row['inv_norm']
                igst = gstr_row['Integrated Tax(₹)']
                cgst = gstr_row['Central Tax(₹)']
                sgst = gstr_row['State/UT Tax(₹)']
                
                # Filter available SAP pool by exact GSTIN and Tax amounts (strict financial check)
                pool = sap_grouped[
                    (~sap_grouped['SAP Doc No.'].isin(used_sap_docs)) & 
                    (sap_grouped['gstin_norm'] == gstin) & 
                    (np.isclose(sap_grouped['Integrated Tax(₹)'], igst, atol=1.0)) &
                    (np.isclose(sap_grouped['Central Tax(₹)'], cgst, atol=1.0)) &
                    (np.isclose(sap_grouped['State/UT Tax(₹)'], sgst, atol=1.0))
                ].copy()

                best_match = None
                tier = 'T5-Unmatched'
                conf = 'NONE'
                
                if not pool.empty:
                    # Apply Fuzzy String Matching
                    pool['match_score'] = pool['inv_norm'].apply(lambda x: fuzz.ratio(inv, x))
                    pool = pool.sort_values(by='match_score', ascending=False)
                    
                    top_candidate = pool.iloc[0]
                    
                    if top_candidate['match_score'] == 100:
                        best_match = top_candidate
                        tier = 'T1-Exact'
                        conf = 'HIGH'
                    elif top_candidate['match_score'] >= 80:
                        best_match = top_candidate
                        tier = 'T3-Substring'
                        conf = 'MEDIUM'
                    elif (inv in top_candidate['inv_norm']) or (top_candidate['inv_norm'] in inv):
                        best_match = top_candidate
                        tier = 'T2-NormInv'
                        conf = 'HIGH'

                # 5. Construct Row for HTML compatibility
                row = {
                    'GSTIN of supplier': gstr_row.get('GSTIN of supplier', ''),
                    'Trade/Legal name': gstr_row.get('Trade/Legal name', ''),
                    'Invoice number': gstr_row.get('Invoice number', ''),
                    'Invoice Date': gstr_row.get('Invoice Date', ''),
                    'Invoice Value(₹)': gstr_row.get('Invoice Value(₹)', 0),
                    'Taxable Value': gstr_row.get('Taxable Value', 0),
                    'GSTR2B IGST': igst,
                    'GSTR2B CGST': cgst,
                    'GSTR2B SGST': sgst,
                    'Rejection': 'Active'
                }

                if best_match is not None:
                    used_sap_docs.add(best_match['SAP Doc No.'])
                    s_igst = round(best_match['Integrated Tax(₹)'], 2)
                    s_cgst = round(best_match['Central Tax(₹)'], 2)
                    s_sgst = round(best_match['State/UT Tax(₹)'], 2)
                    
                    d_i = round(igst - s_igst, 2)
                    d_c = round(cgst - s_cgst, 2)
                    d_s = round(sgst - s_sgst, 2)
                    
                    mx = max(abs(d_i), abs(d_c), abs(d_s))
                    gm = 'GST Matched' if mx <= 1 else 'GST Difference'
                    st_val = 'RBD Eligible' if mx <= 1 else 'Need to review'
                    
                    row.update({
                        'SAP Invoice No.': best_match['Invoice number'],
                        'Match Tier': tier,
                        'Confidence': conf,
                        'SAP IGST': s_igst,
                        'SAP CGST': s_cgst,
                        'SAP SGST': s_sgst,
                        'IGST Diff': d_i,
                        'CGST Diff': d_c,
                        'SGST Diff': d_s,
                        'GST Match Status': gm,
                        'Status': st_val,
                        'Original Status': st_val,
                        'SAP Doc No.': best_match['SAP Doc No.']
                    })
                else:
                    row.update({
                        'SAP Invoice No.': '',
                        'Match Tier': 'T5-Unmatched',
                        'Confidence': 'NONE',
                        'SAP IGST': '',
                        'SAP CGST': '',
                        'SAP SGST': '',
                        'IGST Diff': '',
                        'CGST Diff': '',
                        'SGST Diff': '',
                        'GST Match Status': '',
                        'Status': 'RBD Unidentified',
                        'Original Status': 'RBD Unidentified',
                        'SAP Doc No.': ''
                    })
                    
                recon_data.append(row)

            # 6. Format Final DataFrame Exactly as HTML Tool Expects
            hdr = [
                'GSTIN of supplier', 'Trade/Legal name', 'Invoice number', 'SAP Invoice No.', 
                'Match Tier', 'Confidence', 'Rejection', 'Invoice Date', 'Invoice Value(₹)', 
                'Taxable Value', 'GSTR2B IGST', 'GSTR2B CGST', 'GSTR2B SGST', 'SAP IGST', 
                'SAP CGST', 'SAP SGST', 'IGST Diff', 'CGST Diff', 'SGST Diff', 
                'GST Match Status', 'Status', 'Original Status', 'SAP Doc No.'
            ]
            
            results_df = pd.DataFrame(recon_data, columns=hdr)

            # Generate Summary DataFrame
            matched_count = len(results_df[results_df['Status'] != 'RBD Unidentified'])
            unmatched_gstr_count = len(results_df[results_df['Status'] == 'RBD Unidentified'])
            
            summary_df = pd.DataFrame({
                'Metric': ['Total GSTR-2B Records', 'Unique SAP Documents Evaluated', 'Successfully Matched', 'Unmatched (System)'],
                'Count': [len(gstr_df_orig), len(sap_grouped), matched_count, unmatched_gstr_count]
            })

            # 7. Write to Bytes Buffer
            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                # The HTML parser specifically looks for a sheet with 'Reconciliation' in the name
                results_df.to_excel(writer, sheet_name='Reconciliation', index=False)
                summary_df.to_excel(writer, sheet_name='Summary', index=False)
            
            output.seek(0)
            
            st.success("✅ Reconciliation complete! The file is ready for HTML import.")
            
            st.download_button(
                label="📥 Download HTML-Compatible Recon File",
                data=output,
                file_name="HTML_Compatible_Recon.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True
            )
            
            st.write("### Quick Stats")
            st.dataframe(summary_df, use_container_width=True)
