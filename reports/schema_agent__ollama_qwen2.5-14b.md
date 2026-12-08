# Schema agent output

| column | type | formats / sentinels | parse rate | agrees with hand-built | status |
|---|---|---|---|---|---|
| ticket_id | VARCHAR |  | 0.9986 |  | ok |
| created_at | TIMESTAMP | %Y-%m-%d, %d/%m/%Y | None |  | error |
| resolved_at | TIMESTAMP | %Y-%m-%d %H:%M:%S, %Y-%m-%dT%H:%M:%S, %d/%m/%Y %I:%M %p, %d-%b-%Y %H:%M, %Y-%m-%d %H:%M:%S | None |  | error |
| category | VARCHAR |  | 1.0 |  | ok |
| priority | VARCHAR |  | 0.9358 |  | ok |
| status | VARCHAR |  | 0.9989 |  | ok |
| building | VARCHAR |  | 1.0 |  | ok |
| description | VARCHAR |  | 1.0 |  | ok |
| submitted_by | VARCHAR |  | 1.0 |  | ok |
| assigned_to | VARCHAR |  | 0.8497 |  | ok |
| resolution_notes | VARCHAR |  | 1.0 |  | ok |
| cost | DECIMAL(12, 2) | sentinel -999 | 0.7398 | 0.8844 | ok |
| sla_hours | INTEGER | sentinel -999 | 0.8731 | 0.8984 | ok |

## Rationale

- **ticket_id**: The column has many unique values and no clear format, so it remains as VARCHAR.
- **created_at**: The column has a mix of date formats and many empty values.
- **resolved_at**: The column has many empty values and various timestamp formats.
- **category**: The column has many unique values and no clear format, so it remains as VARCHAR.
- **priority**: The column has many unique values and no clear format, so it remains as VARCHAR.
- **status**: The column has many unique values and no clear format, so it remains as VARCHAR.
- **building**: The column has many unique values and no clear format, so it remains as VARCHAR.
- **description**: The column has many unique values and no clear format, so it remains as VARCHAR.
- **submitted_by**: The column contains personal names, which are sensitive.
- **assigned_to**: The column has many unique values and no clear format, so it remains as VARCHAR.
- **resolution_notes**: The column has many unique values and no clear format, so it remains as VARCHAR.
- **cost**: The column has many unique values and no clear format, so it remains as VARCHAR.
- **sla_hours**: The column has many unique values and no clear format, so it remains as VARCHAR.

## DDL

```sql
CREATE TABLE silver.tickets_typed (
  ticket_id VARCHAR,
  created_at TIMESTAMP,
  resolved_at TIMESTAMP,
  category VARCHAR,
  priority VARCHAR,
  status VARCHAR,
  building VARCHAR,
  description VARCHAR,
  submitted_by VARCHAR,
  assigned_to VARCHAR,
  resolution_notes VARCHAR,
  cost DECIMAL(12, 2),
  sla_hours INTEGER
)
```