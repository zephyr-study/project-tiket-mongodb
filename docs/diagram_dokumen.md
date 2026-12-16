# Diagram Model Dokumen & Rancangan Layar

## 1. Diagram Model Dokumen (`tickets` Collection)

Setiap baris pada `aa_dataset-tickets-multi-lang-5-2-50-version.csv` disimpan sebagai satu dokumen JSON dengan pengelompokan subdokumen (`source_metadata`, `ticket_content`, `classification`) dan transformasi kolom `tag_1` s.d. `tag_8` menjadi satu *embedded array* `tags`.

```mermaid
classDiagram
    class TicketDocument {
        +ObjectId _id
        +int version [required]
        +string[] tags [required, minItems: 1]
    }

    class SourceMetadata {
        +string source_dataset [required]
        +string source_file [required]
        +int source_row_id [required, unique, min: 1]
        +Date imported_at [required]
        +bool pii_masked
    }

    class TicketContent {
        +string|null subject [nullable]
        +string body [required, minLength: 1]
        +string|null answer [nullable]
    }

    class Classification {
        +enum type [Incident|Request|Problem|Change]
        +string queue [required]
        +enum priority [low|medium|high]
        +enum language [en|de]
    }

    TicketDocument *-- SourceMetadata : embeds source_metadata
    TicketDocument *-- TicketContent : embeds ticket_content
    TicketDocument *-- Classification : embeds classification
