import {
  forwardRef,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  Info,
  LoaderCircle,
  X,
} from 'lucide-react';
import { cn } from '../lib/utils';

/* ------------------------------------------------------------------ */
/* Button                                                              */
/* ------------------------------------------------------------------ */

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'ink' | 'danger' | 'soft';
export type ButtonSize = 'sm' | 'md' | 'lg';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: ReactNode;
  iconRight?: ReactNode;
  loading?: boolean;
  full?: boolean;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = 'secondary',
    size = 'md',
    icon,
    iconRight,
    loading = false,
    full = false,
    className,
    children,
    disabled,
    type = 'button',
    ...rest
  },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cn('btn', `btn--${variant}`, `btn--${size}`, full && 'btn--full', className)}
      disabled={disabled || loading}
      {...rest}
    >
      {loading ? (
        <LoaderCircle size={16} className="spin" aria-hidden="true" />
      ) : (
        icon && <span className="btn__icon" aria-hidden="true">{icon}</span>
      )}
      <span className="btn__label">{children}</span>
      {iconRight && !loading && <span className="btn__icon btn__icon--right" aria-hidden="true">{iconRight}</span>}
    </button>
  );
});

/* ------------------------------------------------------------------ */
/* IconButton                                                          */
/* ------------------------------------------------------------------ */

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> {
  label: string;
  children: ReactNode;
  variant?: 'ghost' | 'outline' | 'solid' | 'danger' | 'paper';
  size?: 'sm' | 'md' | 'lg';
}

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, children, variant = 'ghost', size = 'md', className, type = 'button', ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      aria-label={label}
      title={rest.title ?? label}
      className={cn('icon-btn', `icon-btn--${variant}`, `icon-btn--${size}`, className)}
      {...rest}
    >
      {children}
    </button>
  );
});

/* ------------------------------------------------------------------ */
/* Switch                                                              */
/* ------------------------------------------------------------------ */

export interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label?: string;
  id?: string;
  size?: 'sm' | 'md';
  className?: string;
}

export function Switch({
  checked,
  onChange,
  disabled = false,
  label,
  id,
  size = 'md',
  className,
}: SwitchProps) {
  return (
    <button
      id={id}
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      className={cn('switch', `switch--${size}`, checked && 'is-on', className)}
      onClick={() => !disabled && onChange(!checked)}
    >
      <span className="switch__thumb" aria-hidden="true" />
    </button>
  );
}

/* ------------------------------------------------------------------ */
/* Badge / Chip / Notice                                               */
/* ------------------------------------------------------------------ */

export type BadgeTone =
  | 'neutral'
  | 'positive'
  | 'negative'
  | 'warning'
  | 'danger'
  | 'success'
  | 'info'
  | 'gold'
  | 'ink'
  | 'violet'
  | 'teal';

export interface BadgeProps {
  tone?: BadgeTone;
  children: ReactNode;
  dot?: boolean;
  icon?: ReactNode;
  size?: 'sm' | 'md';
  className?: string;
}

export function Badge({ tone = 'neutral', children, dot, icon, size = 'sm', className }: BadgeProps) {
  return (
    <span className={cn('badge', `badge--${tone}`, `badge--${size}`, className)}>
      {dot && <span className="badge__dot" aria-hidden="true" />}
      {icon && <span className="badge__icon" aria-hidden="true">{icon}</span>}
      {children}
    </span>
  );
}

export interface ChipProps {
  children: ReactNode;
  tone?: 'neutral' | 'positive' | 'negative' | 'gold' | 'sage' | 'cinnabar' | 'ink' | 'violet' | 'teal';
  onRemove?: () => void;
  removeLabel?: string;
  className?: string;
  title?: string;
}

export function Chip({
  children,
  tone = 'neutral',
  onRemove,
  removeLabel,
  className,
  title,
}: ChipProps) {
  return (
    <span className={cn('chip', `chip--${tone}`, onRemove && 'chip--removable', className)} title={title}>
      <span className="chip__text">{children}</span>
      {onRemove && (
        <button
          type="button"
          className="chip__remove"
          aria-label={removeLabel ?? `移除 ${typeof children === 'string' ? children : '标签'}`}
          title="移除"
          onClick={(event) => {
            event.stopPropagation();
            onRemove();
          }}
        >
          <X size={11} strokeWidth={2.6} />
        </button>
      )}
    </span>
  );
}

export interface NoticeProps {
  tone?: 'info' | 'warn' | 'error' | 'success';
  children: ReactNode;
  icon?: ReactNode;
  className?: string;
}

export function Notice({ tone = 'info', children, icon, className }: NoticeProps) {
  const fallbackIcon =
    tone === 'warn' || tone === 'error' ? <AlertTriangle size={17} /> : tone === 'success' ? <CheckCircle2 size={17} /> : <Info size={17} />;
  return (
    <div className={cn('notice', `notice--${tone}`, className)} role={tone === 'error' ? 'alert' : undefined}>
      <span className="notice__icon" aria-hidden="true">{icon ?? fallbackIcon}</span>
      <div className="notice__content">{children}</div>
    </div>
  );
}

export interface EmptyStateProps {
  icon?: ReactNode;
  eyebrow?: string;
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({ icon, eyebrow, title, description, action, className }: EmptyStateProps) {
  return (
    <div className={cn('empty-state', className)}>
      {icon && <div className="empty-state__icon" aria-hidden="true">{icon}</div>}
      {eyebrow && <div className="empty-state__eyebrow">{eyebrow}</div>}
      <h3 className="empty-state__title">{title}</h3>
      {description && <div className="empty-state__desc">{description}</div>}
      {action && <div className="empty-state__action">{action}</div>}
    </div>
  );
}

export function Spinner({ label = '加载中', size = 20 }: { label?: string; size?: number }) {
  return (
    <span className="spinner" role="status" aria-label={label}>
      <LoaderCircle size={size} className="spin" aria-hidden="true" />
    </span>
  );
}

export interface FormFieldProps {
  label: ReactNode;
  hint?: ReactNode;
  error?: string;
  required?: boolean;
  htmlFor?: string;
  children: ReactNode;
  className?: string;
}

export function FormField({ label, hint, error, required, htmlFor, children, className }: FormFieldProps) {
  return (
    <div className={cn('form-field', error && 'has-error', className)}>
      <label className="form-field__label" htmlFor={htmlFor}>
        {label}
        {required && <span className="form-field__required" aria-hidden="true"> *</span>}
      </label>
      {children}
      {hint && !error && <div className="form-field__hint">{hint}</div>}
      {error && (
        <div className="form-field__error" role="alert">
          <AlertCircle size={13} aria-hidden="true" /> {error}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Modal                                                               */
/* ------------------------------------------------------------------ */

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title?: ReactNode;
  subtitle?: ReactNode;
  icon?: ReactNode;
  size?: 'sm' | 'md' | 'lg' | 'xl';
  footer?: ReactNode;
  children: ReactNode;
  className?: string;
  closeOnBackdrop?: boolean;
}

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function Modal({
  open,
  onClose,
  title,
  subtitle,
  icon,
  size = 'md',
  footer,
  children,
  className,
  closeOnBackdrop = true,
}: ModalProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const previousActive = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const focusTimer = window.setTimeout(() => {
      const dialog = dialogRef.current;
      if (!dialog) return;
      const target = dialog.querySelector<HTMLElement>('[data-autofocus]') ?? dialog;
      target.focus({ preventScroll: true });
    }, 30);

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const dialog = dialogRef.current;
      if (!dialog) return;
      const focusables = Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
        (element) => element.offsetParent !== null || element === document.activeElement,
      );
      if (focusables.length === 0) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', handleKeyDown, true);
    return () => {
      window.clearTimeout(focusTimer);
      document.removeEventListener('keydown', handleKeyDown, true);
      document.body.style.overflow = previousOverflow;
      previousActive?.focus?.({ preventScroll: true });
    };
  }, [open]);

  if (!open) return null;

  return createPortal(
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (closeOnBackdrop && event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        tabIndex={-1}
        className={cn('modal', `modal--${size}`, className)}
      >
        {(title || subtitle) && (
          <header className="modal__head">
            {icon && <div className="modal__icon" aria-hidden="true">{icon}</div>}
            <div className="modal__heading">
              {title && <h2 id={titleId} className="modal__title">{title}</h2>}
              {subtitle && <div className="modal__subtitle">{subtitle}</div>}
            </div>
            <IconButton label="关闭" size="sm" variant="ghost" onClick={onClose}>
              <X size={17} />
            </IconButton>
          </header>
        )}
        <div className="modal__body">{children}</div>
        {footer && <footer className="modal__footer">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

export interface ConfirmDialogProps {
  open: boolean;
  title: string;
  description?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: 'danger' | 'primary';
  loading?: boolean;
  icon?: ReactNode;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = '确认',
  cancelLabel = '取消',
  tone = 'primary',
  loading = false,
  icon,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  return (
    <Modal
      open={open}
      onClose={() => !loading && onCancel()}
      title={title}
      icon={icon}
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onCancel} disabled={loading}>{cancelLabel}</Button>
          <Button
            variant={tone === 'danger' ? 'danger' : 'primary'}
            onClick={onConfirm}
            loading={loading}
            data-autofocus
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      {description && <div className="confirm-desc">{description}</div>}
    </Modal>
  );
}

/* ------------------------------------------------------------------ */
/* ContextMenu                                                         */
/* ------------------------------------------------------------------ */

export interface ContextMenuItem {
  key?: string;
  label?: string;
  icon?: ReactNode;
  onClick?: () => void;
  danger?: boolean;
  disabled?: boolean;
  divider?: boolean;
  checked?: boolean;
  hint?: string;
}

export interface ContextMenuProps {
  open: boolean;
  x: number;
  y: number;
  items: ContextMenuItem[];
  onClose: () => void;
  minWidth?: number;
}

export function ContextMenu({ open, x, y, items, onClose, minWidth = 208 }: ContextMenuProps) {
  const menuRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ x, y });
  const [adjusted, setAdjusted] = useState(false);

  useLayoutEffect(() => {
    if (!open) return;
    setAdjusted(false);
    const menu = menuRef.current;
    if (!menu) return;
    const rect = menu.getBoundingClientRect();
    const margin = 10;
    const nextX = Math.max(margin, Math.min(x, window.innerWidth - rect.width - margin));
    const nextY = Math.max(margin, Math.min(y, window.innerHeight - rect.height - margin));
    setPos({ x: nextX, y: nextY });
    setAdjusted(true);
  }, [open, x, y, items.length]);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }
    };
    const handleResize = () => onClose();
    document.addEventListener('keydown', handleKeyDown);
    window.addEventListener('resize', handleResize);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('resize', handleResize);
    };
  }, [open, onClose]);

  if (!open) return null;

  return createPortal(
    <div
      className="context-menu-layer"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      onContextMenu={(event) => {
        if (event.target === event.currentTarget) {
          event.preventDefault();
          onClose();
        }
      }}
    >
      <div
        ref={menuRef}
        className="context-menu"
        role="menu"
        style={{
          left: pos.x,
          top: pos.y,
          minWidth,
          visibility: adjusted ? 'visible' : 'hidden',
        }}
      >
        {items.map((item, index) => {
          if (item.divider) {
            return <div key={item.key ?? `divider-${index}`} className="context-menu__divider" role="separator" />;
          }
          return (
            <button
              key={item.key ?? `${item.label ?? 'item'}-${index}`}
              type="button"
              role="menuitem"
              className={cn(
                'context-menu__item',
                item.danger && 'is-danger',
                item.checked && 'is-checked',
              )}
              disabled={item.disabled}
              onClick={() => {
                if (item.disabled) return;
                item.onClick?.();
                onClose();
              }}
            >
              <span className="context-menu__icon" aria-hidden="true">
                {item.checked ? <Check size={15} /> : item.icon}
              </span>
              <span className="context-menu__label">{item.label}</span>
              {item.hint && <span className="context-menu__hint">{item.hint}</span>}
            </button>
          );
        })}
      </div>
    </div>,
    document.body,
  );
}
