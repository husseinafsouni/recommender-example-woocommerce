from sqlalchemy import text
import pandas as pd
import re

# User-item interactions (core for collaborative filtering)
def get_user_product_interactions(engine):
    """Get all user-product interactions (purchases) with variation handling"""
    query = text("""
        SELECT 
            os.customer_id,
            COALESCE(NULLIF(p.post_parent, 0), op.product_id) AS product_id,
            SUM(op.product_qty) AS total_quantity,
            COUNT(DISTINCT op.order_id) AS purchase_count
        FROM wp_wc_order_product_lookup op
        JOIN wp_wc_order_stats os 
            ON op.order_id = os.order_id
        JOIN wp_posts p 
            ON op.product_id = p.ID
        WHERE os.status = 'wc-completed'
          AND p.post_status = 'publish'
          AND p.post_type IN ('product', 'product_variation')
          AND os.customer_id != 0
        GROUP BY os.customer_id, COALESCE(NULLIF(p.post_parent, 0), op.product_id)
    """)
    return pd.read_sql(query, engine)

# All purchases
def get_all_purchases(engine):
    """Get all purchases with variation handling"""
    query = text("""
        SELECT 
            os.customer_id,
            COALESCE(NULLIF(p.post_parent, 0), op.product_id) AS product_id,
            COALESCE(parent.post_title, p.post_title) AS product_name
        FROM wp_wc_order_product_lookup op
        JOIN wp_posts p 
            ON op.product_id = p.ID
        JOIN wp_wc_order_stats os 
            ON op.order_id = os.order_id
        LEFT JOIN wp_posts parent 
            ON p.post_parent = parent.ID 
            AND parent.post_type = 'product'
            AND parent.post_status = 'publish'
        WHERE os.status = 'wc-completed'
          AND p.post_status = 'publish'
          AND p.post_type IN ('product', 'product_variation')
          AND os.customer_id != 0
    """)
    return pd.read_sql(query, engine)

# Product metadata(for content-based filtering)

def get_product_metadata(engine):
    """Retrieve raw product metadata without preprocessing"""
    # 1. Base product info
    base_query = text("""
        SELECT 
            p.ID AS product_id,
            p.post_title AS product_name,
            p.post_content AS description,
            MAX(CASE WHEN pm.meta_key = '_price' THEN pm.meta_value END) AS price,
            MAX(pm_stock.stock_status) AS stock_status,
            MAX(pm_stock.total_sales) AS total_sales
        FROM wp_posts p
        LEFT JOIN wp_postmeta pm 
            ON p.ID = pm.post_id
            AND pm.meta_key = '_price'
        LEFT JOIN wp_wc_product_meta_lookup pm_stock 
            ON p.ID = pm_stock.product_id
        WHERE p.post_type = 'product'
          AND p.post_status = 'publish'
        GROUP BY p.ID
    """)
    df_base = pd.read_sql(base_query, engine)
    
    if df_base.empty:
        return pd.DataFrame(columns=['product_id', 'product_name', 'description', 
                                     'price', 'stock_status', 'total_sales',
                                     'categories', 'tags', 'attributes'])
    
    product_ids = df_base['product_id'].tolist()
    id_list = ','.join(map(str, product_ids))

    # 2. Categories and tags
    tax_query = text(f"""
        SELECT 
            tr.object_id AS product_id,
            COALESCE(GROUP_CONCAT(DISTINCT 
                CASE WHEN tt.taxonomy = 'product_cat' THEN t.name END
                SEPARATOR ', '
            ), '') AS categories,
            COALESCE(GROUP_CONCAT(DISTINCT 
                CASE WHEN tt.taxonomy = 'product_tag' THEN t.name END
                SEPARATOR ', '
            ), '') AS tags
        FROM wp_term_relationships tr
        JOIN wp_term_taxonomy tt 
            ON tr.term_taxonomy_id = tt.term_taxonomy_id
        JOIN wp_terms t 
            ON tt.term_id = t.term_id
        WHERE tr.object_id IN ({id_list})
          AND tt.taxonomy IN ('product_cat', 'product_tag')
        GROUP BY tr.object_id
    """)
    df_tax = pd.read_sql(tax_query, engine)

    # 3. Attributes
    attributes_query = text(f"""
        SELECT 
            a.product_id,
            COALESCE(GROUP_CONCAT(DISTINCT CONCAT(a.taxonomy, ':', t.name) SEPARATOR '|'), '') AS attributes
        FROM wp_wc_product_attributes_lookup a
        JOIN wp_terms t ON a.term_id = t.term_id
        WHERE a.product_id IN ({id_list})
        GROUP BY a.product_id
    """)
    df_attributes = pd.read_sql(attributes_query, engine)

    # Merge all data
    df = df_base.merge(df_tax, on='product_id', how='left') \
                .merge(df_attributes, on='product_id', how='left')
    
    # Fill missing text with empty strings
    text_cols = ['categories', 'tags', 'attributes']
    df[text_cols] = df[text_cols].fillna('')
    
    return df

# Frequently bought-together pairs

def get_product_cooccurrences(engine, min_cooccurrence=5):
    """Get frequently bought-together product pairs"""
    query = text("""
        SELECT 
            LEAST(p1.master_id, p2.master_id) AS product_a,
            GREATEST(p1.master_id, p2.master_id) AS product_b,
            COUNT(DISTINCT p1.order_id) AS cooccurrence_count
        FROM (
            SELECT 
                op.order_id,
                COALESCE(pv.post_parent, op.product_id) AS master_id
            FROM wp_wc_order_product_lookup op
            LEFT JOIN wp_posts pv 
                ON op.product_id = pv.ID 
                AND pv.post_type = 'product_variation'
        ) p1
        JOIN (
            SELECT 
                op.order_id,
                COALESCE(pv.post_parent, op.product_id) AS master_id 
            FROM wp_wc_order_product_lookup op
            LEFT JOIN wp_posts pv 
                ON op.product_id = pv.ID 
                AND pv.post_type = 'product_variation'
        ) p2 USING (order_id)
        JOIN wp_wc_order_stats os USING (order_id)
        LEFT JOIN wp_users u ON os.customer_id = u.ID
        WHERE 
            os.status = 'wc-completed'
            AND p1.master_id != p2.master_id
            AND (u.user_login NOT LIKE 'test%' OR u.ID IS NULL)
        GROUP BY 1,2
        HAVING cooccurrence_count >= :min_cooccurrence
    """)
    return pd.read_sql(query, engine, params={"min_cooccurrence": min_cooccurrence})

# Customer preferences by category

def get_customer_category_preferences(engine):
    """Get customer preferences based on purchased categories"""
    query = text("""
        SELECT 
            os.customer_id,
            t.name AS category,
            SUM(op.product_qty) AS total_quantity,
            COUNT(DISTINCT op.order_id) AS purchase_count
        FROM wp_wc_order_product_lookup op
        JOIN wp_wc_order_stats os 
            ON op.order_id = os.order_id
        JOIN wp_term_relationships tr 
            ON op.product_id = tr.object_id
        JOIN wp_term_taxonomy tt 
            ON tr.term_taxonomy_id = tt.term_taxonomy_id
        JOIN wp_terms t 
            ON tt.term_id = t.term_id
        WHERE tt.taxonomy = 'product_cat'
            AND os.status = 'wc-completed'
        GROUP BY os.customer_id, t.name
    """)
    return pd.read_sql(query, engine)

# Product content embeddings

def get_product_content_embeddings(engine):
    """Get product text data for embedding generation, optimized version"""
    query = text("""
        SELECT 
            p.ID AS product_id,
            p.post_title AS title,
            p.post_content AS description,
            
            (
                SELECT GROUP_CONCAT(DISTINCT t.name SEPARATOR ', ')
                FROM wp_wc_product_attributes_lookup a
                JOIN wp_terms t ON a.term_id = t.term_id
                WHERE a.product_id = p.ID
            ) AS attributes

        FROM wp_posts p
        WHERE p.post_type = 'product'
          AND p.post_status = 'publish'
    """)
    return pd.read_sql(query, engine)

# User demographic features

def get_user_demographics(engine):
    """Get user demographic features for hybrid recommendations"""
    query = text("""
        SELECT 
            cl.customer_id,
            cl.country,
            cl.city,
            DATE_FORMAT(cl.date_registered, '%Y') AS registration_year,
            um_points.meta_value AS loyalty_points
        FROM wp_wc_customer_lookup cl
        LEFT JOIN wp_usermeta um_points 
            ON cl.user_id = um_points.user_id 
            AND um_points.meta_key = '_ywpar_user_total_points'
    """)
    return pd.read_sql(query, engine)

def get_product_names(product_ids, engine):
    query = text(f"""
        SELECT ID, post_title 
        FROM wp_posts 
        WHERE ID IN ({','.join(map(str, product_ids))})
    """)
    return pd.read_sql(query, engine).set_index('ID')['post_title'].to_dict()

def get_customer_purchase_history(customer_id, engine):
    query = text("""
        SELECT 
            op.product_id,  -- Add product ID here
            p.post_title AS product_name, 
            op.date_created, 
            op.product_qty
        FROM wp_wc_order_product_lookup op
        JOIN wp_posts p ON op.product_id = p.ID
        JOIN wp_wc_order_stats os ON op.order_id = os.order_id
        WHERE os.customer_id = :customer_id
        ORDER BY op.date_created DESC
    """)
    return pd.read_sql(query, engine, params={"customer_id": customer_id})

def get_customer_info(customer_id, engine):
    """
    Retrieve comprehensive customer information by customer_id
    Returns a dictionary with customer details, order history, and preferences
    """
    # Main customer information query
    customer_query = text("""
        SELECT 
            c.customer_id,
            c.first_name,
            c.last_name,
            c.email,
            c.date_registered,
            c.date_last_active,
            c.country,
            c.city,
            c.postcode,
            u.phone,
            COUNT(DISTINCT os.order_id) AS total_orders,
            COALESCE(SUM(os.net_total), 0) AS lifetime_value,
            COALESCE(AVG(os.net_total), 0) AS avg_order_value,
            MAX(os.date_created) AS last_order_date
        FROM wp_wc_customer_lookup c
        LEFT JOIN wp_wc_order_stats os 
            ON c.customer_id = os.customer_id 
            AND os.status = 'wc-completed'
        LEFT JOIN (
            SELECT user_id, meta_value AS phone
            FROM wp_usermeta
            WHERE meta_key = 'billing_phone'
        ) u ON c.user_id = u.user_id
        WHERE c.customer_id = :customer_id
        GROUP BY c.customer_id, c.first_name, c.last_name, c.email, 
                 c.date_registered, c.date_last_active, c.country, 
                 c.city, c.postcode, u.phone
    """)
    
    # Preferred category query
    category_query = text("""
        WITH customer_products AS (
            SELECT 
                COALESCE(NULLIF(p.post_parent, 0), op.product_id) AS main_product_id,
                SUM(op.product_qty) AS total_qty
            FROM wp_wc_order_product_lookup op
            JOIN wp_wc_order_stats os 
                ON op.order_id = os.order_id 
                AND os.status = 'wc-completed'
            JOIN wp_posts p 
                ON op.product_id = p.ID
            WHERE os.customer_id = :customer_id
            GROUP BY main_product_id
        )
        SELECT t.name AS preferred_category
        FROM customer_products cp
        JOIN wp_term_relationships rel 
            ON cp.main_product_id = rel.object_id
        JOIN wp_term_taxonomy tax 
            ON rel.term_taxonomy_id = tax.term_taxonomy_id 
            AND tax.taxonomy = 'product_cat'
        JOIN wp_terms t 
            ON tax.term_id = t.term_id
        GROUP BY t.term_id, t.name
        ORDER BY SUM(cp.total_qty) DESC
        LIMIT 1
    """)
    
    with engine.connect() as conn:
        # Execute main customer query
        customer_df = pd.read_sql(customer_query, conn, params={"customer_id": customer_id})
        
        # Execute preferred category query
        category_df = pd.read_sql(category_query, conn, params={"customer_id": customer_id})
        
        if customer_df.empty:
            return {"error": f"Customer {customer_id} not found"}
        
        # Combine results
        customer_info = customer_df.iloc[0].to_dict()
        customer_info["preferred_category"] = category_df["preferred_category"].iloc[0] if not category_df.empty else None
        
        # Calculate activity status
        last_active = customer_info["date_last_active"] or customer_info["last_order_date"]
        customer_info["activity_status"] = "Active" if last_active else "Inactive"
        
        # Format values
        customer_info["lifetime_value"] = float(customer_info["lifetime_value"])
        customer_info["avg_order_value"] = float(customer_info["avg_order_value"])
        
        return customer_info

def get_product_by_id(engine, product_id):
    """Retrieve comprehensive product information by product ID"""
    # Use SQLAlchemy connection for proper parameter binding
    with engine.connect() as conn:
        # 1. Base product information
        base_query = text("""
            SELECT 
                p.ID AS product_id,
                p.post_title AS product_name,
                p.post_content AS description,
                MAX(CASE WHEN pm.meta_key = '_price' THEN pm.meta_value END) AS price,
                lookup.stock_status,
                lookup.total_sales,
                lookup.sku,
                lookup.average_rating
            FROM wp_posts p
            LEFT JOIN wp_postmeta pm 
                ON p.ID = pm.post_id AND pm.meta_key = '_price'
            LEFT JOIN wp_wc_product_meta_lookup lookup 
                ON p.ID = lookup.product_id
            WHERE p.ID = :product_id
              AND p.post_type = 'product'
              AND p.post_status = 'publish'
            GROUP BY p.ID
        """)
        df_base = pd.read_sql(base_query, conn, params={'product_id': product_id})
        
        if df_base.empty:
            return None
        
        # 2. Categories
        categories_query = text("""
            SELECT GROUP_CONCAT(t.name SEPARATOR ', ') AS categories
            FROM wp_term_relationships tr
            JOIN wp_term_taxonomy tt 
                ON tr.term_taxonomy_id = tt.term_taxonomy_id
            JOIN wp_terms t 
                ON tt.term_id = t.term_id
            WHERE tr.object_id = :product_id
              AND tt.taxonomy = 'product_cat'
        """)
        df_categories = pd.read_sql(categories_query, conn, 
                                   params={'product_id': product_id})
        
        # 3. Tags
        tags_query = text("""
            SELECT GROUP_CONCAT(t.name SEPARATOR ', ') AS tags
            FROM wp_term_relationships tr
            JOIN wp_term_taxonomy tt 
                ON tr.term_taxonomy_id = tt.term_taxonomy_id
            JOIN wp_terms t 
                ON tt.term_id = t.term_id
            WHERE tr.object_id = :product_id
              AND tt.taxonomy = 'product_tag'
        """)
        df_tags = pd.read_sql(tags_query, conn, 
                             params={'product_id': product_id})
        
        # 4. Attributes
        attributes_query = text("""
            SELECT GROUP_CONCAT(CONCAT(a.taxonomy, ':', t.name) SEPARATOR '|') AS attributes
            FROM wp_wc_product_attributes_lookup a
            JOIN wp_terms t 
                ON a.term_id = t.term_id
            WHERE a.product_id = :product_id
        """)
        df_attributes = pd.read_sql(attributes_query, conn, 
                                   params={'product_id': product_id})
    
    # Combine results into dictionary
    product_data = df_base.iloc[0].to_dict()
    
    # Add optional fields
    product_data['categories'] = df_categories['categories'].iloc[0] if not df_categories.empty else ''
    product_data['tags'] = df_tags['tags'].iloc[0] if not df_tags.empty else ''
    product_data['attributes'] = df_attributes['attributes'].iloc[0] if not df_attributes.empty else ''
    
    return product_data

# Get all transactions

def get_all_transactions(engine):
    """Get all transactions (transaction_id, item_id) for market basket analysis"""

    query = text("""
        WITH valid_orders AS (
            SELECT 
                opl.order_id
            FROM 
                wp_wc_order_product_lookup opl
            INNER JOIN 
                wp_wc_order_stats os 
                ON opl.order_id = os.order_id
            WHERE 
                os.status = 'wc-completed'
                AND opl.product_id != 0
                AND os.date_created >= NOW() - INTERVAL 1 YEAR
            GROUP BY 
                opl.order_id
            HAVING 
                COUNT(DISTINCT opl.product_id) > 1
        )
        SELECT DISTINCT
            opl.order_id AS transaction_id,
            opl.product_id AS item_id
        FROM 
            wp_wc_order_product_lookup opl
        INNER JOIN 
            valid_orders vo 
            ON opl.order_id = vo.order_id
        ORDER BY 
            opl.order_id;
    """)

    return pd.read_sql(query, engine)

# User purchase squences (for sequential recommendations)
def get_sequential_purchase_data(engine):
    query = text("""
        SELECT
            os.customer_id,
            os.date_created AS order_date,
            opl.product_id
        FROM
            wp_wc_order_stats os
        JOIN
            wp_wc_order_product_lookup opl ON os.order_id = opl.order_id
        WHERE
            os.status = 'wc-completed'
            AND opl.product_id != 0
            AND os.customer_id IS NOT NULL
            AND os.customer_id > 0
            AND os.date_created >= NOW() - INTERVAL 1 YEAR
        ORDER BY
            os.customer_id,
            os.date_created
    """)
    return pd.read_sql(query, engine)
